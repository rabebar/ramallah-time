"""LajnaFlex: a building committee's dues, expenses and receipts. Mounted under /lajna on the RT Studio site.

One person per building edits (admin); up to two others only read. The server enforces it, not the page.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import date, timedelta
from urllib.parse import quote, urlsplit

from flask import Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, send_file, send_from_directory, session, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from debtflex.app import client_ip, password_problem, payment_details, record, rt_whatsapp, token_from, too_many
from debtflex.app import Problem as SharedProblem
from debtflex.store import clean_name, customer_tel, local_phone, money, new_password, now, parse, stamp, units
from lajnaflex import store
from lajnaflex.store import db

app = Flask(__name__)
VERSION = "8"  # changes with every release, so phones load the new files
LOGIN_URL = "https://rtstudio.store/lajna/login?install=1"  # the same page signs in and installs


def account_text(phone, password):
    return (f"1. افتح الرابط واضغط «تحميل البرنامج على الهاتف»:\n{LOGIN_URL}\n\n2. ادخل بهذه البيانات:\nرقم الجوال: 0{phone}\nكلمة المرور: {password}\n\n"
            "يمكنك تغيير كلمة المرور من الإعدادات.")


def secret_key():
    """Its own key: a LajnaFlex cookie is never valid on FLEX, DebtFlex or the main site."""
    main_key = os.getenv("SECRET_KEY")
    if main_key:
        return hmac.new(main_key.encode(), b"lajnaflex-session-key-v1", hashlib.sha256).hexdigest()
    if os.getenv("RENDER"):
        raise RuntimeError("SECRET_KEY must be set")
    return "local-lajnaflex-key"


app.secret_key = secret_key()
app.config.update(
    SESSION_COOKIE_NAME="lajnaflex_session", SESSION_COOKIE_PATH="/lajna" if os.getenv("RENDER") else "/",
    SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=bool(os.getenv("RENDER")),
    PERMANENT_SESSION_LIFETIME=timedelta(days=60), MAX_CONTENT_LENGTH=8 * 1024 * 1024, SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=30))
app.jinja_env.filters["money"] = money
app.jinja_env.filters["day"] = lambda v: f"{int(v[8:10])}/{int(v[5:7])}/{v[:4]}" if v else ""

OPEN_ENDPOINTS = {"static", "login", "login_post", "register", "register_post", "health", "service_worker", "manifest", "receipt", "receipt_photo"}
VIEWER_WRITES = {"logout", "change_password"}
ALWAYS = VIEWER_WRITES | {"claim", "cancel_claim"}  # the rest of the writing stops when the subscription ends; reading never does


@app.errorhandler(SharedProblem)
def show_problem(problem):
    return jsonify(ok=False, error=problem.message, **problem.extra), problem.code


Problem = SharedProblem


@app.errorhandler(HTTPException)
def http_error(error):
    if request.path.startswith("/api/"):
        return jsonify(ok=False, error={413: "الصورة كبيرة جداً.", 404: "غير موجود."}.get(error.code, "تعذر تنفيذ الطلب.")), error.code
    return (render_template("message.html", title="الصفحة غير موجودة"), 404) if error.code == 404 else error


@app.before_request
def guard():
    writing = request.method not in ("GET", "HEAD", "OPTIONS")
    if writing:
        source = request.headers.get("Origin") or request.headers.get("Referer")
        if source and urlsplit(source).netloc.lower() != request.host.lower():
            return ("طلب مرفوض.", 403)
        if request.path.startswith("/api/") and request.headers.get("X-LajnaFlex") != "1":
            return ("طلب مرفوض.", 403)
    if request.endpoint in OPEN_ENDPOINTS or request.endpoint is None:
        return None
    user = building = None
    if session.get("user_id"):
        with db() as c:
            user = c.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
            building = c.execute("SELECT * FROM buildings WHERE id=?", (user["building_id"],)).fetchone() if user else None
    if not user or not building or session.get("pw") != fingerprint(user["password_hash"]):
        session.clear()
        if request.path.startswith("/api/"):
            return jsonify(ok=False, error="انتهت الجلسة. سجّل الدخول من جديد.", login=True), 401
        return redirect(url_for("login"))
    g.user, g.building, g.admin = user, building, user["role"] == "admin"
    if writing and not g.admin and request.endpoint not in VIEWER_WRITES:
        raise Problem("حسابك للقراءة فقط. التعديل لمسؤول اللجنة.", 403)
    if writing and request.endpoint not in ALWAYS and not store.is_open(building):
        raise Problem("الحساب متوقف. بيانات العمارة محفوظة، تواصل مع RT Studio." if building["status"] == "suspended"
                      else "انتهت المدة. بيانات العمارة محفوظة، ويعود التسجيل بعد الاشتراك.", 402)
    return None


@app.after_request
def headers(response):
    for key, value in {
        "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex",
        "Referrer-Policy": "no-referrer" if request.endpoint == "receipt" else "strict-origin-when-cross-origin",
        "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                                   "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self' blob:; "
                                   "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"}.items():
        response.headers.setdefault(key, value)
    if request.endpoint not in ("static", "photo", "show_building"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.context_processor
def common():
    return {"version": VERSION}


def fingerprint(password_hash):
    return hmac.new(app.secret_key.encode(), password_hash.encode(), hashlib.sha256).hexdigest()[:20]


def sign_in(user_id, password_hash):
    session.clear()
    session.permanent = True
    session["user_id"], session["pw"] = user_id, fingerprint(password_hash)


def prefix(value):
    return "972" if value == "972" else "970"


# ---------- accounts ----------
@app.get("/login")
def login():
    return redirect(url_for("home")) if session.get("user_id") else render_template("login.html")


@app.post("/login")
def login_post():
    phone, ip, user = local_phone(request.form.get("phone")), "ip:" + client_ip(), None
    with db(write=True) as c:
        locked = too_many(c, phone or "?", 8, 15) or too_many(c, ip, 30, 15)
        if not locked:
            user = c.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone() if phone else None
            if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
                c.execute("DELETE FROM login_failures WHERE key=?", (phone,))
                c.execute("UPDATE buildings SET last_seen=? WHERE id=?", (stamp(), user["building_id"]))
            else:
                user = None
                record(c, phone or "?", ip)
    if user:
        sign_in(user["id"], user["password_hash"])
        return redirect(url_for("home"))
    flash("محاولات دخول خاطئة كثيرة. حاول بعد 15 دقيقة." if locked else "رقم الجوال أو كلمة المرور غير صحيحة.")
    return render_template("login.html", phone=request.form.get("phone", "")[:20]), 401


@app.get("/register")
def register():
    return redirect(url_for("home")) if session.get("user_id") else render_template("register.html", form={})


@app.post("/register")
def register_post():
    name, person = clean_name(request.form.get("building")), clean_name(request.form.get("full_name"))
    phone, password = local_phone(request.form.get("phone")), request.form.get("password", "")
    problem = ("اكتب اسم العمارة واسمك." if not name or not person else "رقم الجوال غير صحيح. مثال: 0599000111" if not phone
               else password_problem(password, request.form.get("password_confirm", ""), phone))
    if not problem:
        with db(write=True) as c:
            key = "signup:" + client_ip()
            if too_many(c, key, 5, 24 * 60):
                problem = "أُنشئت حسابات كثيرة من هذا الجهاز اليوم. تواصل مع RT Studio عبر واتساب."
            elif c.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
                problem = "رقم الجوال مسجّل من قبل. سجّل الدخول."
            else:
                cc, password_hash = prefix(request.form.get("cc")), generate_password_hash(password)
                building_id = c.execute("INSERT INTO buildings(name,cc,start,created_at,ends_at) VALUES(?,?,?,?,?)",
                                        (name, cc, stamp()[:7], stamp(), stamp(now() + timedelta(days=store.TRIAL_DAYS)))).lastrowid
                user_id = c.execute("INSERT INTO users(building_id,full_name,phone,cc,password_hash,role,created_at) VALUES(?,?,?,?,?,'admin',?)",
                                    (building_id, person, phone, cc, password_hash, stamp())).lastrowid
                record(c, key)
    if problem:
        flash(problem)
        return render_template("register.html", form=request.form), 400
    sign_in(user_id, password_hash)
    return redirect(url_for("home"))


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ---------- the app ----------
@app.get("/")
def home():
    store.daily_cleanup()
    return render_template("app.html")


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def write_log(c, text):
    c.execute("INSERT INTO log(building_id,who,text,at) VALUES(?,?,?,?)", (g.building["id"], g.user["full_name"], text[:300], stamp()))


def own(c, table, row_id):
    row = c.execute(f"SELECT * FROM {table} WHERE id=? AND building_id=?", (row_id, g.building["id"])).fetchone()
    if not row:
        raise Problem("غير موجود. حدّث الصفحة.", 404)
    return row


def amount_from(value, zero=False):
    text = str(value if value is not None else "").strip()
    if zero and not text.translate(str.maketrans("٠", "0")).strip("0."):
        return 0
    amount = units(text)
    if not amount:
        raise Problem("المبلغ غير صحيح.")
    return amount


def day_from(value):
    try:
        day = date.fromisoformat(str(value))
    except ValueError:
        raise Problem("التاريخ غير صحيح.")
    if not "2000" <= day.isoformat() <= stamp()[:10]:
        raise Problem("التاريخ لا يمكن أن يكون بعد اليوم.")
    return day.isoformat()


def whole(value, low, high, text):
    try:
        number = int(str(value).strip())
    except ValueError:
        raise Problem(text)
    if not low <= number <= high:
        raise Problem(text)
    return number


def flat_name(flat):
    return f"{flat['name'] or 'بدون اسم'} (شقة {flat['label']})"


def state(c, **extra):
    building_id = g.building["id"]
    b = c.execute("SELECT * FROM buildings WHERE id=?", (building_id,)).fetchone()
    rows = lambda sql: [dict(row) for row in c.execute(sql, (building_id,))]
    sent = {}
    for row in c.execute("SELECT r.* FROM reminders r JOIN flats f ON f.id=r.flat_id WHERE f.building_id=? AND r.month=?", (building_id, stamp()[:7])):
        sent[row["flat_id"]] = row["sent_at"]
    waiting = c.execute("SELECT 1 FROM claims WHERE building_id=? AND status='waiting'", (building_id,)).fetchone()
    sub = {"open": store.is_open(b), "trial": bool(b["trial"]), "suspended": b["status"] == "suspended", "waiting": bool(waiting),
           "ends": b["ends_at"][:10], "days": (parse(b["ends_at"]).date() - now().date()).days}
    data = {"sub": sub, "me": {"id": g.user["id"], "name": g.user["full_name"], "admin": g.admin}, "today": stamp()[:10], "cats": store.CATEGORIES,
            "b": {"name": b["name"], "start": b["start"], "open": b["opening"], "cc": b["cc"], "photo": (b["photo"] or "")[:8]}, "sent": sent,
            "fees": rows("SELECT since,amount amt FROM fees WHERE building_id=? ORDER BY since"),
            "flats": [{**f, "pre": json.loads(f["pre"]), "svc": json.loads(f["svc"])} for f in rows("SELECT id,floor f,label n,name,tel,old,since,pre,svc FROM flats WHERE building_id=? ORDER BY floor,id")],
            "pays": rows("SELECT id,no,flat_id flat,amount amt,day d,photo IS NOT NULL photo,link FROM payments WHERE building_id=? AND deleted_at IS NULL ORDER BY id"),
            "exps": rows("SELECT id,category cat,amount amt,day d,note t,photo IS NOT NULL photo FROM expenses WHERE building_id=? AND deleted_at IS NULL ORDER BY day DESC,id DESC"),
            "posts": rows("SELECT id,kind,text t,who,done,day d FROM posts WHERE building_id=? ORDER BY id DESC"),
            "users": rows("SELECT id,full_name name,phone,role FROM users WHERE building_id=? ORDER BY id")}
    return jsonify(ok=True, state=data, **extra)


@app.get("/api/state")
def get_state():
    with db() as c:
        return state(c)


@app.get("/api/log")
def get_log():
    with db() as c:
        return jsonify(ok=True, log=[dict(r) for r in c.execute("SELECT who,text,at FROM log WHERE building_id=? ORDER BY id DESC LIMIT 200", (g.building["id"],))])


@app.post("/api/setup")
def setup():
    data, building_id = body(), g.building["id"]
    floors = data.get("floors")
    if not isinstance(floors, list) or not 1 <= len(floors) <= 40:
        raise Problem("اكتب عدد الطوابق.")
    floors = [whole(n, 0, 12, "عدد الشقق في كل طابق من 0 إلى 12.") for n in floors]
    if not 1 <= sum(floors) <= store.MAX_FLATS:
        raise Problem("اكتب عدد الشقق.")
    fee, opening = amount_from(data.get("fee")), amount_from(data.get("open"), zero=True)
    with db(write=True) as c:
        if c.execute("SELECT 1 FROM flats WHERE building_id=?", (building_id,)).fetchone():
            raise Problem("العمارة مجهّزة من قبل. حدّث الصفحة.")
        label = 0
        for floor, count in enumerate(floors, 1):
            for _ in range(count):
                label += 1
                c.execute("INSERT INTO flats(building_id,floor,label) VALUES(?,?,?)", (building_id, floor, str(label)))
        c.execute("INSERT INTO fees(building_id,since,amount) VALUES(?,?,?)", (building_id, stamp()[:7], fee))
        c.execute("UPDATE buildings SET start=?,opening=? WHERE id=?", (stamp()[:7], opening, building_id))
        write_log(c, f"جهّز العمارة: {label} شقة، والاشتراك {money(fee)}")
        return state(c)


def remove_flat(c, flat_id):
    flat = own(c, "flats", flat_id)
    if c.execute("SELECT 1 FROM payments WHERE flat_id=?", (flat_id,)).fetchone():
        raise Problem(f"سُجّلت دفعات على {flat_name(flat)}، فلا تُحذف.")
    c.execute("DELETE FROM flats WHERE id=?", (flat_id,))
    write_log(c, f"حذف {flat_name(flat)}")


def change_flats(c, add, remove):
    """add: {floor: how many}, remove: exactly the flats the person was shown."""
    building_id = g.building["id"]
    if not isinstance(add, dict) or not isinstance(remove, list):
        raise Problem("تعذر تغيير عدد الشقق. حدّث الصفحة.")
    for flat_id in remove:
        remove_flat(c, whole(flat_id, 1, 10 ** 12, "تعذر تغيير عدد الشقق."))
    labels = [int(r["label"]) for r in c.execute("SELECT label FROM flats WHERE building_id=?", (building_id,)) if r["label"].isdecimal()]
    last = max(labels, default=0)
    for floor, count in sorted((whole(f, 1, 40, "الحد الأقصى 40 طابقاً."), whole(n, 0, 12, "الحد الأقصى 12 شقة في الطابق.")) for f, n in add.items()):
        for _ in range(count):
            last += 1
            c.execute("INSERT INTO flats(building_id,floor,label,since) VALUES(?,?,?,?)", (building_id, floor, str(last), stamp()[:7]))
            write_log(c, f"أضاف شقة {last} في الطابق {floor}")
    if not 1 <= c.execute("SELECT COUNT(*) FROM flats WHERE building_id=?", (building_id,)).fetchone()[0] <= store.MAX_FLATS:
        raise Problem(f"عدد الشقق من 1 إلى {store.MAX_FLATS}.")


@app.post("/api/building")
def edit_building():
    data, b = body(), g.building
    name = clean_name(data.get("name"))
    fee, opening = amount_from(data.get("fee"), zero=True), amount_from(data.get("open"), zero=True)
    if not name:
        raise Problem("اكتب اسم العمارة.")
    with db(write=True) as c:
        old = c.execute("SELECT amount FROM fees WHERE building_id=? ORDER BY since DESC LIMIT 1", (b["id"],)).fetchone()
        c.execute("UPDATE buildings SET name=?,opening=? WHERE id=?", (name, opening, b["id"]))
        if old and old["amount"] != fee:
            c.execute("INSERT INTO fees(building_id,since,amount) VALUES(?,?,?) ON CONFLICT(building_id,since) DO UPDATE SET amount=excluded.amount", (b["id"], stamp()[:7], fee))
            write_log(c, f"غيّر الاشتراك الشهري من {money(old['amount'])} إلى {money(fee)}")
        if opening != b["opening"]:
            write_log(c, f"غيّر رصيد البداية من {money(b['opening'])} إلى {money(opening)}")
        if data.get("add") or data.get("remove"):
            change_flats(c, data.get("add") or {}, data.get("remove") or [])
        return state(c)


MONTH = r"20\d\d-(0[1-9]|1[0-2])"


def services(value):
    """Monthly charges on one flat on top of the fee, such as a rented store room."""
    if not isinstance(value, list) or len(value) > 5:
        raise Problem("الحد الأقصى 5 خدمات للشقة.")
    result = []
    for row in value:
        name = clean_name(row.get("name"), 30) if isinstance(row, dict) else ""
        if not name:
            raise Problem("اكتب اسم الخدمة، مثل إيجار مخزن.")
        since, until = str(row.get("from")), str(row.get("to") or "")
        if not re.fullmatch(MONTH, since) or (until and (not re.fullmatch(MONTH, until) or until < since)):
            raise Problem(f"شهور «{name}» غير صحيحة.")
        result.append({"name": name, "amt": amount_from(row.get("amt")), "from": since, "to": until})
    return result


def old_months(value, before):
    """Unpaid months from before the program: a debt on the flat only. The fund sees it when it is paid."""
    if not isinstance(value, dict) or len(value) > 330:
        raise Problem("الشهور السابقة غير صحيحة.")
    months = {}
    for month in sorted(value):
        if not re.fullmatch(MONTH, month) or month >= before:
            raise Problem("الشهور السابقة يجب أن تكون قبل بدء البرنامج.")
        months[month] = amount_from(value[month])
    return months


@app.post("/api/flats/<int:flat_id>")
def edit_flat(flat_id):
    data = body()
    label, name, old = clean_name(data.get("label"), 10), clean_name(data.get("name"), 40), amount_from(data.get("old"), zero=True)
    tel = customer_tel(data.get("tel"), prefix(data.get("cc") or g.building["cc"]))
    if not label:
        raise Problem("اكتب رقم الشقة.")
    if tel is None:
        raise Problem("رقم الجوال غير صحيح. مثال: 0599000111")
    with db(write=True) as c:
        flat = own(c, "flats", flat_id)
        if c.execute("SELECT 1 FROM flats WHERE building_id=? AND label=? AND id!=?", (g.building["id"], label, flat_id)).fetchone():
            raise Problem("يوجد شقة بهذا الرقم.")
        before = json.loads(flat["pre"])
        pre = old_months(data["pre"], max(flat["since"], g.building["start"])) if "pre" in data else before
        had = json.loads(flat["svc"])
        svc = services(data["svc"]) if "svc" in data else had
        c.execute("UPDATE flats SET label=?,name=?,tel=?,old=?,pre=?,svc=? WHERE id=?",
                  (label, name, tel, old, json.dumps(pre), json.dumps(svc, ensure_ascii=False), flat_id))
        if svc != had:
            write_log(c, f"غيّر بدل الخدمات على شقة {label}: " + ("، ".join(f"{x['name']} {money(x['amt'])}" for x in svc) or "لا شيء"))
        if pre != before:
            write_log(c, f"غيّر الشهور السابقة على شقة {label}: {len(pre)} شهر، المجموع {money(sum(pre.values()))}")
        if tel[:4] in ("9705", "9725"):  # the next flat starts on the prefix used last
            c.execute("UPDATE buildings SET cc=? WHERE id=?", (tel[:3], g.building["id"]))
        if old != flat["old"]:
            write_log(c, f"غيّر المبلغ السابق على شقة {label} من {money(flat['old'])} إلى {money(old)}")
        if name != flat["name"]:
            write_log(c, f"غيّر اسم ساكن شقة {label} إلى {name or 'بدون اسم'}")
        return state(c)


def set_building_photo(name):
    with db(write=True) as c:
        old = c.execute("SELECT photo FROM buildings WHERE id=?", (g.building["id"],)).fetchone()["photo"]
        c.execute("UPDATE buildings SET photo=? WHERE id=?", (name, g.building["id"]))
        reply = state(c)
    store.remove_photo(g.building["id"], old)
    return reply


@app.post("/api/building/photo")
def building_photo():
    name, note = take_photo()
    if not name:
        raise Problem(note or "اختر صورة.")
    return set_building_photo(name)


@app.post("/api/building/photo/delete")
def no_building_photo():
    return set_building_photo(None)


@app.get("/photo/building")
def show_building():
    response = send_photo(g.building["id"], g.building["photo"])
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


@app.post("/api/flats/<int:flat_id>/delete")
def delete_flat(flat_id):
    with db(write=True) as c:
        remove_flat(c, flat_id)
        return state(c)


def take_photo():
    """(name, note). The numbers are saved even when there is no room for the picture."""
    upload = request.files.get("photo")
    if not upload:
        return None, None
    if not store.room_for_photos():
        return None, "حُفظ بدون الصورة: مساحة الصور امتلأت. أبلغ RT Studio."
    try:
        return store.save_photo(g.building["id"], upload.read()), None
    except ValueError:
        raise Problem("الصورة غير صالحة. صوّر مرة أخرى.")


@app.post("/api/payments")
def add_payment():
    token, amount, day = token_from(request.form.get("token")), amount_from(request.form.get("amount")), day_from(request.form.get("day"))
    photo, note = take_photo()
    try:
        with db(write=True) as c:
            flat = own(c, "flats", request.form.get("flat", type=int))
            known = c.execute("SELECT id FROM payments WHERE building_id=? AND token=?", (g.building["id"], token)).fetchone()
            if known:  # sent twice because the network dropped: saved once
                store.remove_photo(g.building["id"], photo)
                return state(c, id=known["id"])
            c.execute("UPDATE buildings SET receipts=receipts+1 WHERE id=?", (g.building["id"],))
            no = c.execute("SELECT receipts FROM buildings WHERE id=?", (g.building["id"],)).fetchone()[0]
            payment_id = c.execute("INSERT INTO payments(building_id,flat_id,no,amount,day,photo,token,link,created_at,created_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
                                   (g.building["id"], flat["id"], no, amount, day, photo, token, secrets.token_urlsafe(16), stamp(), g.user["id"])).lastrowid
            write_log(c, f"سجّل دفعة {money(amount)} من {flat_name(flat)}، وصل {no}")
            return state(c, id=payment_id, note=note)
    except BaseException:
        store.remove_photo(g.building["id"], photo)
        raise


@app.post("/api/payments/<int:payment_id>/photo")
def payment_photo(payment_id):
    photo, note = take_photo()
    if not photo:
        raise Problem(note or "اختر صورة.")
    with db(write=True) as c:
        payment = own(c, "payments", payment_id)
        c.execute("UPDATE payments SET photo=? WHERE id=?", (photo, payment_id))
        write_log(c, f"أضاف صورة لوصل {payment['no']}")
        reply = state(c, id=payment_id)
    store.remove_photo(g.building["id"], payment["photo"])
    return reply


@app.post("/api/expenses")
def save_expense():
    expense_id, category = request.form.get("id", type=int), request.form.get("category")
    token, amount, day = token_from(request.form.get("token")), amount_from(request.form.get("amount")), day_from(request.form.get("day"))
    text = clean_name(request.form.get("note"), 120)
    if category not in store.CATEGORIES:
        raise Problem("اختر نوع المصروف.")
    photo, note = take_photo()
    replaced = None
    try:
        with db(write=True) as c:
            if expense_id:
                old = own(c, "expenses", expense_id)
                replaced = old["photo"] if photo else None
                c.execute("UPDATE expenses SET category=?,amount=?,day=?,note=?,photo=COALESCE(?,photo) WHERE id=?", (category, amount, day, text, photo, expense_id))
                write_log(c, f"عدّل مصروف {old['category']} من {money(old['amount'])} إلى {category} {money(amount)}")
            elif c.execute("SELECT 1 FROM expenses WHERE building_id=? AND token=?", (g.building["id"], token)).fetchone():
                store.remove_photo(g.building["id"], photo)
            else:
                c.execute("INSERT INTO expenses(building_id,category,amount,day,note,photo,token,created_at,created_by) VALUES(?,?,?,?,?,?,?,?,?)",
                          (g.building["id"], category, amount, day, text, photo, token, stamp(), g.user["id"]))
                write_log(c, f"سجّل مصروف {category} {money(amount)}" + (f" ({text})" if text else ""))
            reply = state(c, note=note)
    except BaseException:
        store.remove_photo(g.building["id"], photo)
        raise
    store.remove_photo(g.building["id"], replaced)
    return reply


@app.post("/api/<any(payments,expenses):table>/<int:row_id>/<any(delete,restore):action>")
def remove_money(table, row_id, action):
    with db(write=True) as c:
        row = own(c, table, row_id)
        c.execute(f"UPDATE {table} SET deleted_at=? WHERE id=?", (stamp() if action == "delete" else None, row_id))
        what = f"وصل {row['no']} بقيمة {money(row['amount'])}" if table == "payments" else f"مصروف {row['category']} {money(row['amount'])}"
        write_log(c, ("حذف " if action == "delete" else "أعاد ") + what)
        return state(c)


@app.post("/api/posts")
def add_post():
    data = body()
    text, kind = clean_name(data.get("text"), 500), data.get("kind")
    if not text or kind not in ("notice", "repair"):
        raise Problem("اكتب النص.")
    with db(write=True) as c:
        c.execute("INSERT INTO posts(building_id,kind,text,who,day) VALUES(?,?,?,?,?)", (g.building["id"], kind, text, clean_name(data.get("who"), 60), stamp()[:10]))
        return state(c)


@app.post("/api/posts/<int:post_id>/<any(toggle,delete):action>")
def change_post(post_id, action):
    with db(write=True) as c:
        own(c, "posts", post_id)
        c.execute("DELETE FROM posts WHERE id=?" if action == "delete" else "UPDATE posts SET done=1-done WHERE id=?", (post_id,))
        return state(c)


@app.post("/api/reminders/<int:flat_id>/<any(sent,unsent):action>")
def reminder(flat_id, action):
    with db(write=True) as c:
        own(c, "flats", flat_id)
        if action == "sent":
            c.execute("INSERT INTO reminders(flat_id,month,sent_at) VALUES(?,?,?) ON CONFLICT(flat_id,month) DO UPDATE SET sent_at=excluded.sent_at", (flat_id, stamp()[:7], stamp()))
        else:
            c.execute("DELETE FROM reminders WHERE flat_id=? AND month=?", (flat_id, stamp()[:7]))
        return state(c)


# ---------- the committee's accounts ----------
def login_details(name, phone, cc, password):
    text = (f"مرحباً {name}، هذا حسابك في برنامج لجنة العمارة «{g.building['name']}»، للقراءة فقط.\n\n" + account_text(phone, password))
    return {"name": name, "phone": "0" + phone, "password": password, "link": f"https://wa.me/{cc}{phone}?text={quote(text)}"}


@app.post("/api/users")
def add_user():
    data = body()
    name, phone, password = clean_name(data.get("name"), 60), local_phone(data.get("phone")), new_password()
    if not name or not phone:
        raise Problem("اكتب الاسم ورقم جوال صحيحاً.")
    cc = prefix(data.get("cc") or g.building["cc"])
    with db(write=True) as c:
        if c.execute("SELECT COUNT(*) FROM users WHERE building_id=? AND role='viewer'", (g.building["id"],)).fetchone()[0] >= store.VIEWERS:
            raise Problem("الحد الأقصى حسابان للقراءة. احذف حساباً لإضافة غيره.")
        if c.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
            raise Problem("هذا الرقم مسجّل في البرنامج. استخدم رقماً آخر.")
        c.execute("INSERT INTO users(building_id,full_name,phone,cc,password_hash,role,created_at) VALUES(?,?,?,?,?,'viewer',?)",
                  (g.building["id"], name, phone, cc, generate_password_hash(password), stamp()))
        write_log(c, f"أضاف حساب قراءة لـ {name}")
        return state(c, fresh=login_details(name, phone, cc, password))


@app.post("/api/users/<int:user_id>/<any(password,delete):action>")
def manage_user(user_id, action):
    with db(write=True) as c:
        user = own(c, "users", user_id)
        if user["role"] != "viewer":
            raise Problem("لا يمكن تغيير هذا الحساب من هنا.")
        if action == "delete":
            c.execute("DELETE FROM users WHERE id=?", (user_id,))
            write_log(c, f"حذف حساب {user['full_name']}")
            return state(c)
        password = new_password()
        c.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), user_id))
        c.execute("DELETE FROM login_failures WHERE key=?", (user["phone"],))
        write_log(c, f"أنشأ كلمة مرور جديدة لـ {user['full_name']}")
        return state(c, fresh=login_details(user["full_name"], user["phone"], user["cc"], password))


@app.post("/api/password")
def change_password():
    data = body()
    new = str(data.get("new") or "")
    if not check_password_hash(g.user["password_hash"], str(data.get("current") or "")):
        raise Problem("كلمة المرور الحالية غير صحيحة.")
    problem = password_problem(new, str(data.get("again") or ""), g.user["phone"])
    if problem:
        raise Problem(problem)
    password_hash = generate_password_hash(new)
    with db(write=True) as c:
        c.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, g.user["id"]))
    session["pw"] = fingerprint(password_hash)
    return jsonify(ok=True)


# ---------- subscription ----------
def claim_link(months, amount):
    return rt_whatsapp(f"مرحبا، حوّلت {amount} شيقل لاشتراك لجنة فليكس.\nالعمارة: {g.building['name']}\nالاشتراك: {store.PLAN_NAMES[months]}\n"
                       f"رمز التحويل: {store.transfer_code(g.building['id'])}")


def last_claim():
    with db() as c:
        return c.execute("SELECT * FROM claims WHERE building_id=? ORDER BY id DESC LIMIT 1", (g.building["id"],)).fetchone()


@app.get("/subscription")
def subscription():
    last = last_claim()
    return render_template("subscription.html", b=g.building, admin=g.admin, open=store.is_open(g.building), prices=store.PRICES, names=store.PLAN_NAMES,
                           claim=last if last and last["status"] in ("waiting", "rejected") else None,
                           claim_link=claim_link(last["months"], last["amount"]) if last else "",
                           help_link=rt_whatsapp(f"مرحبا، بدي أسأل عن اشتراك لجنة فليكس. العمارة: {g.building['name']}"))


@app.get("/subscription/pay")
def pay():
    months, last = request.args.get("months", type=int), last_claim()
    if not g.admin or months not in store.PRICES or g.building["status"] == "suspended" or (last and last["status"] == "waiting"):
        return redirect(url_for("subscription"))
    amount = store.PRICES[months]
    return render_template("pay.html", months=months, name=store.PLAN_NAMES[months], amount=amount, details=payment_details(),
                           code=store.transfer_code(g.building["id"]), link=claim_link(months, amount),
                           ask=rt_whatsapp(f"مرحبا، بدي أدفع اشتراك لجنة فليكس: {store.PLAN_NAMES[months]}، {amount} شيقل.\nالعمارة: {g.building['name']}"))


@app.post("/subscription/claim")
def claim():
    """The committee says the money was sent. Nothing is switched on here: RT Studio does that after seeing the money."""
    months = request.form.get("months", type=int)
    if months in store.PRICES and g.building["status"] != "suspended":
        with db(write=True) as c:
            if not c.execute("SELECT 1 FROM claims WHERE building_id=? AND status='waiting'", (g.building["id"],)).fetchone():
                c.execute("INSERT INTO claims(building_id,months,amount,created_at) VALUES(?,?,?,?)", (g.building["id"], months, store.PRICES[months], stamp()))
    return redirect(url_for("subscription"))


@app.post("/subscription/claim/cancel")
def cancel_claim():
    with db(write=True) as c:
        c.execute("UPDATE claims SET status='cancelled',decided_at=? WHERE building_id=? AND status='waiting'", (stamp(), g.building["id"]))
    return redirect(url_for("subscription"))


@app.get("/subscription/qr.png")
def payment_qr():
    from flex_dryclean.app import db as flex_db
    with flex_db() as c:
        row = c.execute("SELECT qr FROM rt_payment_details WHERE id=1").fetchone()
    return Response(row["qr"], mimetype="image/png") if g.admin and row and row["qr"] else abort(404)


# ---------- pictures and receipts ----------
def send_photo(building_id, name):
    path = store.photo_path(building_id, name) if name else None
    if not path or not path.is_file():
        abort(404)
    return send_file(path, mimetype="image/jpeg")


@app.get("/photo/<any(payments,expenses):table>/<int:row_id>")
def photo(table, row_id):
    with db() as c:
        row = c.execute(f"SELECT photo FROM {table} WHERE id=? AND building_id=?", (row_id, g.building["id"])).fetchone()
    response = send_photo(g.building["id"], row["photo"] if row else None)
    response.headers["Cache-Control"] = "private, no-cache"
    return response


def receipt_row(link):
    with db() as c:
        row = c.execute("""SELECT p.*,f.label,f.name,b.name building FROM payments p JOIN flats f ON f.id=p.flat_id JOIN buildings b ON b.id=p.building_id
                           WHERE p.link=?""", (link[:60],)).fetchone()
    return row or abort(404)


@app.get("/r/<link>")
def receipt(link):
    """What the resident opens from WhatsApp, with no account: only this one receipt, behind a link nobody can guess."""
    return render_template("receipt.html", p=receipt_row(link))


@app.get("/r/<link>/photo.jpg")
def receipt_photo(link):
    row = receipt_row(link)
    if row["deleted_at"]:
        abort(404)
    return send_photo(row["building_id"], row["photo"])


# ---------- installing on the phone ----------
@app.get("/manifest.webmanifest")
def manifest():
    base = url_for("home")
    icon = lambda size, purpose: {"src": url_for("static", filename=f"icons/icon-{size}.png"), "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}
    response = jsonify(name="لجنة فليكس", short_name="لجنة فليكس", id=base, start_url=base, scope=base, display="standalone", lang="ar", dir="rtl",
                       background_color="#0f1b3d", theme_color="#0f1b3d", icons=[icon(192, "any"), icon(512, "any"), icon(512, "maskable")])
    response.mimetype = "application/manifest+json"
    return response


@app.get("/sw.js")
def service_worker():
    return send_from_directory(app.static_folder, "sw.js", mimetype="text/javascript")


@app.get("/health")
def health():
    return jsonify(ok=True, app="LajnaFlex")


store.init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8540")))
