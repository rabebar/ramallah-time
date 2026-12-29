"""DebtFlex: a shop's debts from pictures of its invoices. Mounted under /debtflex on the RT Studio site."""
from __future__ import annotations

import hashlib
import hmac
import io
import os
import re
import secrets
from datetime import timedelta
from urllib.parse import quote, urlsplit

from flask import Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, send_file, send_from_directory, session, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from debtflex import store
from debtflex.store import clean_name, db, money, norm, stamp, units

app = Flask(__name__)
WHATSAPP = "970592776784"
VERSION = "3"  # changes with every release, so phones load the new files


def secret_key():
    """Its own key: a DebtFlex cookie is never valid on FLEX or the main site."""
    main_key = os.getenv("SECRET_KEY")
    if main_key:
        return hmac.new(main_key.encode(), b"debtflex-session-key-v1", hashlib.sha256).hexdigest()
    if os.getenv("RENDER"):
        raise RuntimeError("SECRET_KEY must be set")
    return "local-debtflex-key"


app.secret_key = secret_key()
app.config.update(
    SESSION_COOKIE_NAME="debtflex_session",
    SESSION_COOKIE_PATH="/debtflex" if os.getenv("RENDER") else "/",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.getenv("RENDER")),
    PERMANENT_SESSION_LIFETIME=timedelta(days=60),
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=30),
)
app.jinja_env.filters["money"] = money
app.jinja_env.filters["day"] = lambda value: f"{int(value[8:10])}/{int(value[5:7])}/{value[:4]}" if value else ""

OPEN_ENDPOINTS = {"static", "login", "login_post", "register", "register_post", "health", "service_worker", "manifest"}
OWNER_ENDPOINTS = {"settings", "save_shop", "change_password", "create_staff", "manage_staff", "pay", "claim", "cancel_claim", "payment_qr", "export"}
# These add new debts: they stop when the subscription ends. Reading, statements and customers' payments go on,
# so a customer who paid is never asked to pay again.
NEEDS_SUBSCRIPTION = {"add_invoice"}


class Problem(Exception):
    def __init__(self, message, code=400, **extra):
        self.message, self.code, self.extra = message, code, extra


@app.errorhandler(Problem)
def show_problem(problem):
    return jsonify(ok=False, error=problem.message, **problem.extra), problem.code


@app.errorhandler(HTTPException)
def http_error(error):
    if request.path.startswith("/api/"):
        text = {413: "الصورة كبيرة جداً.", 404: "غير موجود."}.get(error.code, "تعذر تنفيذ الطلب.")
        return jsonify(ok=False, error=text), error.code
    if error.code == 404:
        return render_template("message.html", title="الصفحة غير موجودة"), 404
    return error


# ---------- safety ----------
@app.before_request
def guard():
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        source = request.headers.get("Origin") or request.headers.get("Referer")
        if source and urlsplit(source).netloc.lower() != request.host.lower():
            return ("طلب مرفوض.", 403)
        if request.path.startswith("/api/") and request.headers.get("X-DebtFlex") != "1":
            return ("طلب مرفوض.", 403)
    if request.endpoint in OPEN_ENDPOINTS or request.endpoint is None:
        return None
    api = request.path.startswith("/api/")
    user = shop = None
    if session.get("user_id"):
        with db() as connection:
            user = connection.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
            shop = connection.execute("SELECT * FROM shops WHERE id=?", (user["shop_id"],)).fetchone() if user else None
    if not user or not shop or session.get("pw") != fingerprint(user["password_hash"]):
        session.clear()
        return (jsonify(ok=False, error="انتهت الجلسة. سجّل الدخول من جديد.", login=True), 401) if api else redirect(url_for("login"))
    g.user, g.shop, g.owner = user, shop, user["role"] == "owner"
    if request.endpoint in OWNER_ENDPOINTS and not g.owner:
        if api:
            raise Problem("هذه الخطوة لصاحب المحل فقط.", 403)
        return redirect(url_for("home"))
    if request.endpoint in NEEDS_SUBSCRIPTION and not store.is_open(shop):
        raise Problem("انتهى الاشتراك. ديونك محفوظة، وتعود الإضافة بعد التجديد.", 402, expired=True)
    return None


@app.after_request
def headers(response):
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
    response.headers.setdefault("Content-Security-Policy", (
        "default-src 'self'; script-src 'self' 'wasm-unsafe-eval' blob:; worker-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self' data: blob:; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"))
    if request.endpoint not in ("static", "photo"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.context_processor
def common():
    return {"version": VERSION, "currencies": store.CURRENCIES, "shop": g.get("shop"), "user": g.get("user"), "owner": g.get("owner")}


def fingerprint(password_hash):
    """Changes with the password, so older sessions stop working."""
    return hmac.new(app.secret_key.encode(), password_hash.encode(), hashlib.sha256).hexdigest()[:20]


def client_ip():
    # Cloudflare, in front of Render, sets this header itself.
    return (request.headers.get("CF-Connecting-IP") or request.remote_addr or "unknown")[:64]


def too_many(connection, key, limit, minutes):
    since = stamp(store.now() - timedelta(minutes=minutes))
    return connection.execute("SELECT COUNT(*) FROM login_failures WHERE key=? AND failed_at>=?", (key, since)).fetchone()[0] >= limit


def record(connection, *keys):
    connection.executemany("INSERT INTO login_failures(key,failed_at) VALUES(?,?)", [(key, stamp()) for key in keys])


def password_problem(password, confirmation, phone=""):
    if len(password) < 8 or len(password) > 200:
        return "كلمة المرور يجب أن تكون 8 خانات على الأقل."
    if len(set(password)) < 4 or password in "01234567890123456789" or (phone and phone in password):
        return "كلمة المرور سهلة التخمين. لا تستخدم رقم جوالك أو أرقاماً متتالية."
    return "كلمتا المرور غير متطابقتين." if password != confirmation else None


def sign_in(user_id, password_hash):
    session.clear()
    session.permanent = True
    session["user_id"], session["pw"] = user_id, fingerprint(password_hash)


# ---------- account pages ----------
@app.get("/login")
def login():
    return redirect(url_for("home")) if session.get("user_id") else render_template("login.html")


@app.post("/login")
def login_post():
    phone = store.local_phone(request.form.get("phone"))
    ip = "ip:" + client_ip()
    user, locked = None, False
    with db(write=True) as connection:
        locked = too_many(connection, phone or "?", 8, 15) or too_many(connection, ip, 30, 15)
        if not locked:
            user = connection.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone() if phone else None
            if user and check_password_hash(user["password_hash"], request.form.get("password", "")):
                connection.execute("DELETE FROM login_failures WHERE key=?", (phone,))
                connection.execute("UPDATE shops SET last_seen=? WHERE id=?", (stamp(), user["shop_id"]))
            else:
                user = None
                record(connection, phone or "?", ip)
    if locked:
        flash("محاولات دخول خاطئة كثيرة. حاول بعد 15 دقيقة، أو تواصل مع RT Studio.")
    elif not user:
        flash("رقم الجوال أو كلمة المرور غير صحيحة.")
    else:
        sign_in(user["id"], user["password_hash"])
        return redirect(url_for("home"))
    return render_template("login.html", phone=request.form.get("phone", "")[:20]), 401


@app.get("/register")
def register():
    return redirect(url_for("home")) if session.get("user_id") else render_template("register.html", form={})


@app.post("/register")
def register_post():
    shop_name, owner = clean_name(request.form.get("shop_name")), clean_name(request.form.get("full_name"))
    phone, password = store.local_phone(request.form.get("phone")), request.form.get("password", "")
    problem = None
    if not shop_name or not owner:
        problem = "اكتب اسم المحل واسم صاحبه."
    elif not phone:
        problem = "رقم الجوال غير صحيح. مثال: 0599000111"
    problem = problem or password_problem(password, request.form.get("password_confirm", ""), phone)
    if not problem:
        with db(write=True) as connection:
            key = "signup:" + client_ip()
            if too_many(connection, key, 5, 24 * 60):
                problem = "أُنشئت حسابات كثيرة من هذا الجهاز اليوم. تواصل مع RT Studio عبر واتساب."
            elif connection.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
                problem = "رقم الجوال مسجّل من قبل. سجّل الدخول، أو تواصل معنا إذا نسيت كلمة المرور."
            else:
                _, user_id = store.create_shop(connection, shop_name, owner, phone, request.form.get("cc"), password, currency=request.form.get("currency"))
                record(connection, key)
                password_hash = connection.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()[0]
    if problem:
        flash(problem)
        return render_template("register.html", form=request.form), 400
    sign_in(user_id, password_hash)
    return redirect(url_for("home"))


@app.post("/logout")
def logout():
    session.clear()
    response = redirect(url_for("login", out=1))
    return response


@app.get("/settings")
def settings():
    with db() as connection:
        staff = connection.execute("SELECT * FROM users WHERE shop_id=? AND role='staff' ORDER BY id", (g.shop["id"],)).fetchall()
    return render_template("settings.html", staff=staff, fresh=session.pop("fresh_staff", None), open=store.is_open(g.shop))


@app.post("/settings/shop")
def save_shop():
    name = clean_name(request.form.get("shop_name"))
    currency = request.form.get("currency", g.shop["currency"])
    if name and currency in store.CURRENCIES:
        with db(write=True) as connection:
            connection.execute("UPDATE shops SET name=?,currency=? WHERE id=?", (name, currency, g.shop["id"]))
        flash("حُفظت بيانات المحل. الديون المسجلة سابقاً تبقى بعملتها.", "ok")
    else:
        flash("اكتب اسم المحل.")
    return redirect(url_for("settings"))


@app.post("/settings/password")
def change_password():
    new = request.form.get("new_password", "")
    if not check_password_hash(g.user["password_hash"], request.form.get("current_password", "")):
        flash("كلمة المرور الحالية غير صحيحة.")
        return redirect(url_for("settings"))
    problem = password_problem(new, request.form.get("new_password_confirm", ""), g.user["phone"])
    if problem:
        flash(problem)
        return redirect(url_for("settings"))
    password_hash = generate_password_hash(new)
    with db(write=True) as connection:
        connection.execute("UPDATE users SET password_hash=? WHERE id=?", (password_hash, g.user["id"]))
    session["pw"] = fingerprint(password_hash)
    flash("تغيّرت كلمة المرور.", "ok")
    return redirect(url_for("settings"))


STAFF_LIMIT = 3


def staff_login(name, phone, cc, password):
    text = (f"مرحبا {name}، هذا حسابك على DebtFlex في {g.shop['name']}.\nرابط الدخول: https://www.rtstudio.store/debtflex/login\n"
            f"رقم الجوال: 0{phone}\nكلمة المرور: {password}")
    session["fresh_staff"] = {"name": name, "phone": "0" + phone, "password": password, "link": f"https://wa.me/{cc}{phone}?text={quote(text)}"}


@app.post("/settings/staff")
def create_staff():
    name, phone = clean_name(request.form.get("full_name")), store.local_phone(request.form.get("phone"))
    cc = "972" if request.form.get("cc") == "972" else "970"
    problem = None if name and phone else "اكتب اسم الموظف ورقم جوال صحيحاً."
    password = store.new_password()
    if not problem:
        with db(write=True) as connection:
            if connection.execute("SELECT COUNT(*) FROM users WHERE shop_id=? AND role='staff'", (g.shop["id"],)).fetchone()[0] >= STAFF_LIMIT:
                problem = f"الحد الأقصى {STAFF_LIMIT} موظفين. احذف حساباً لإضافة غيره."
            elif connection.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
                problem = "هذا الرقم مسجّل على DebtFlex. استخدم رقماً آخر."
            else:
                connection.execute("INSERT INTO users(shop_id,full_name,phone,cc,password_hash,role,can_pay,created_at) VALUES(?,?,?,?,?,'staff',?,?)",
                                   (g.shop["id"], name, phone, cc, generate_password_hash(password), int(bool(request.form.get("can_pay"))), stamp()))
    if problem:
        flash(problem)
    else:
        staff_login(name, phone, cc, password)
    return redirect(url_for("settings") + "#staff")


@app.post("/settings/staff/<int:user_id>/<any(password,delete,allow,deny):action>")
def manage_staff(user_id, action):
    password = store.new_password()
    with db(write=True) as connection:
        worker = connection.execute("SELECT * FROM users WHERE id=? AND shop_id=? AND role='staff'", (user_id, g.shop["id"])).fetchone()
        if not worker:
            abort(404)
        if action == "delete":
            connection.execute("DELETE FROM users WHERE id=?", (user_id,))
            flash(f"حُذف حساب {worker['full_name']}، ولم يعد بإمكانه الدخول.", "ok")
        elif action == "password":
            connection.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), user_id))
            connection.execute("DELETE FROM login_failures WHERE key=?", (worker["phone"],))
        else:
            connection.execute("UPDATE users SET can_pay=? WHERE id=?", (int(action == "allow"), user_id))
    if action == "password":
        staff_login(worker["full_name"], worker["phone"], worker["cc"], password)
    return redirect(url_for("settings") + "#staff")


# ---------- subscription ----------
def rt_whatsapp(text):
    return f"https://wa.me/{WHATSAPP}?text={quote(text)}"


def claim_link(shop, months, amount):
    return rt_whatsapp(f"مرحبا، حوّلت {amount} شيقل لاشتراك DebtFlex.\nالمحل: {shop['name']}\nالاشتراك: {store.PLAN_NAMES[months]}\n"
                       f"رمز التحويل: {store.transfer_code(shop['id'])}")


def payment_details():
    """RT Studio's bank details, kept once for all its programs in FLEX's database."""
    from flex_dryclean import pricing
    from flex_dryclean.app import db as flex_db
    with flex_db() as connection:
        details = pricing.payment_details(connection)
        return ({**details, "iban_text": pricing.spaced(details["iban"])}) if details else None


def waiting_claim(connection):
    return connection.execute("SELECT * FROM claims WHERE shop_id=? ORDER BY id DESC LIMIT 1", (g.shop["id"],)).fetchone()


@app.get("/subscription")
def subscription():
    with db() as connection:
        last = waiting_claim(connection)
        rows = connection.execute("SELECT currency,COUNT(*) n,SUM(amount-paid) total FROM invoices WHERE shop_id=? AND settled_at IS NULL AND deleted_at IS NULL GROUP BY currency",
                                  (g.shop["id"],)).fetchall()
        saved = {"n": sum(row["n"] for row in rows), "total": " و ".join(money(total, code) for code, total in store.totals(rows))}
    return render_template("subscription.html", open=store.is_open(g.shop), prices=store.PRICES, names=store.PLAN_NAMES, saved=saved,
                           claim=last if last and last["status"] in ("waiting", "rejected") else None,
                           claim_link=claim_link(g.shop, last["months"], last["amount"]) if last else "",
                           help_link=rt_whatsapp(f"مرحبا، بدي أسأل عن اشتراك DebtFlex. المحل: {g.shop['name']}"))


@app.get("/subscription/pay")
def pay():
    months = request.args.get("months", type=int)
    with db() as connection:
        last = waiting_claim(connection)
    if months not in store.PRICES or g.shop["status"] == "suspended" or (last and last["status"] == "waiting"):
        return redirect(url_for("subscription"))
    amount = store.PRICES[months]
    return render_template("pay.html", months=months, name=store.PLAN_NAMES[months], amount=amount, details=payment_details(),
                           code=store.transfer_code(g.shop["id"]), link=claim_link(g.shop, months, amount),
                           ask=rt_whatsapp(f"مرحبا، بدي أدفع اشتراك DebtFlex: {store.PLAN_NAMES[months]}، {amount} شيقل.\nالمحل: {g.shop['name']}"))


@app.post("/subscription/claim")
def claim():
    """The owner says the money was sent. Nothing is switched on here: RT Studio does that after seeing the money."""
    months = request.form.get("months", type=int)
    if months in store.PRICES and g.shop["status"] != "suspended":
        with db(write=True) as connection:
            if not connection.execute("SELECT 1 FROM claims WHERE shop_id=? AND status='waiting'", (g.shop["id"],)).fetchone():
                connection.execute("INSERT INTO claims(shop_id,months,amount,created_at) VALUES(?,?,?,?)", (g.shop["id"], months, store.PRICES[months], stamp()))
    return redirect(url_for("subscription"))


@app.post("/subscription/claim/cancel")
def cancel_claim():
    with db(write=True) as connection:
        connection.execute("UPDATE claims SET status='cancelled',decided_at=? WHERE shop_id=? AND status='waiting'", (stamp(), g.shop["id"]))
    return redirect(url_for("subscription"))


@app.get("/subscription/qr.png")
def payment_qr():
    from flex_dryclean.app import db as flex_db
    with flex_db() as connection:
        row = connection.execute("SELECT qr FROM rt_payment_details WHERE id=1").fetchone()
    if not row or not row["qr"]:
        abort(404)
    return Response(row["qr"], mimetype="image/png")


# ---------- the app ----------
@app.get("/")
def home():
    store.daily_cleanup()
    return render_template("app.html")


def customer_or_404(connection, customer_id):
    row = connection.execute("SELECT * FROM customers WHERE id=? AND shop_id=?", (customer_id, g.shop["id"])).fetchone()
    if not row:
        raise Problem("هذا الزبون غير موجود.", 404)
    return row


def invoice_or_404(connection, invoice_id):
    row = connection.execute("SELECT * FROM invoices WHERE id=? AND shop_id=?", (invoice_id, g.shop["id"])).fetchone()
    if not row:
        raise Problem("هذه الفاتورة غير موجودة.", 404)
    return row


def need_money_right():
    if not g.user["can_pay"]:
        raise Problem("هذه الخطوة تحتاج إذناً من صاحب المحل.", 403)


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def token_from(value):
    value = str(value or "")
    if not re.fullmatch(r"[A-Za-z0-9-]{10,60}", value):
        raise Problem("تعذر الحفظ. أعد فتح الصفحة وحاول مرة أخرى.")
    return value


OPEN_DEBT = "settled_at IS NULL AND deleted_at IS NULL"


def currency_from(value, default):
    value = value or default
    if value not in store.CURRENCIES:
        raise Problem("العملة غير معروفة.")
    return value


def subscription_state():
    shop = g.shop
    end = store.parse(shop["ends_at"])
    return {"open": store.is_open(shop), "trial": bool(shop["trial"]), "suspended": shop["status"] == "suspended",
            "days": (end.date() - store.now().date()).days, "ends": shop["ends_at"]}


@app.get("/api/state")
def state():
    with db() as connection:
        rows = connection.execute(
            f"""SELECT c.id,c.name n,c.tel,COUNT(i.id) uses,
                       COUNT(CASE WHEN i.settled_at IS NULL THEN i.id END) count,
                       MIN(CASE WHEN i.settled_at IS NULL THEN i.created_at END) oldest
                FROM customers c LEFT JOIN invoices i ON i.customer_id=c.id AND i.deleted_at IS NULL
                WHERE c.shop_id=? GROUP BY c.id ORDER BY uses DESC,c.id""", (g.shop["id"],)).fetchall()
        owed = {}
        for row in connection.execute(f"SELECT customer_id,currency,SUM(amount-paid) total FROM invoices WHERE shop_id=? AND {OPEN_DEBT} GROUP BY customer_id,currency", (g.shop["id"],)):
            owed.setdefault(row["customer_id"], []).append(row)
        waiting = connection.execute("SELECT 1 FROM claims WHERE shop_id=? AND status='waiting'", (g.shop["id"],)).fetchone()
    return jsonify(ok=True, me=g.user["id"], shop=g.shop["name"], owner=g.owner, can_pay=bool(g.user["can_pay"]), cur=g.shop["currency"],
                   currencies={code: {"n": name, "s": sign, "d": places} for code, (name, sign, places) in store.CURRENCIES.items()},
                   customers=[{**dict(row), "owe": dict(store.totals(owed.get(row["id"], [])))} for row in rows],
                   sub={**subscription_state(), "waiting": bool(waiting)}, today=stamp()[:10])


def invoice_json(row):
    return {"id": row["id"], "cur": row["currency"], "amount": row["amount"], "paid": row["paid"], "at": row["created_at"], "photo": bool(row["photo"]), "settled": row["settled_at"]}


def customer_json(connection, customer):
    invoices = connection.execute(f"SELECT * FROM invoices WHERE customer_id=? AND {OPEN_DEBT} ORDER BY created_at,id", (customer["id"],)).fetchall()
    settled = connection.execute("SELECT * FROM invoices WHERE customer_id=? AND settled_at IS NOT NULL AND deleted_at IS NULL ORDER BY settled_at DESC,id DESC LIMIT 30",
                                 (customer["id"],)).fetchall()
    payments = connection.execute("SELECT id,amount,currency cur,got_amount got,got_currency got_cur,created_at at FROM payments WHERE customer_id=? AND undone_at IS NULL ORDER BY id DESC LIMIT 30", (customer["id"],)).fetchall()
    owe = {}
    for row in invoices:
        owe[row["currency"]] = owe.get(row["currency"], 0) + row["amount"] - row["paid"]
    return {"id": customer["id"], "n": customer["name"], "tel": customer["tel"], "owe": {code: owe[code] for code in store.CURRENCIES if code in owe},
            "open": [invoice_json(row) for row in invoices], "settled": [invoice_json(row) for row in settled], "payments": [dict(row) for row in payments]}


@app.get("/api/customers/<int:customer_id>")
def customer(customer_id):
    with db() as connection:
        return jsonify(ok=True, customer=customer_json(connection, customer_or_404(connection, customer_id)))


@app.post("/api/customers/<int:customer_id>")
def edit_customer(customer_id):
    data = body()
    with db(write=True) as connection:
        row = customer_or_404(connection, customer_id)
        name = clean_name(data.get("name", row["name"]))
        tel = store.customer_tel(data["tel"], data.get("cc")) if "tel" in data else row["tel"]
        if not name:
            raise Problem("اكتب اسم الزبون.")
        if tel is None:
            raise Problem("رقم الجوال غير صحيح. مثال: 0599000111")
        if connection.execute("SELECT 1 FROM customers WHERE shop_id=? AND norm=? AND id!=?", (g.shop["id"], norm(name), customer_id)).fetchone():
            raise Problem("يوجد زبون بهذا الاسم. أضف كلمة تميّزه.")
        connection.execute("UPDATE customers SET name=?,norm=?,tel=? WHERE id=?", (name, norm(name), tel, customer_id))
        return jsonify(ok=True, customer=customer_json(connection, customer_or_404(connection, customer_id)))


@app.post("/api/customers/<int:customer_id>/delete")
def delete_customer(customer_id):
    need_money_right()
    with db(write=True) as connection:
        customer_or_404(connection, customer_id)
        if connection.execute(f"SELECT 1 FROM invoices WHERE customer_id=? AND {OPEN_DEBT}", (customer_id,)).fetchone():
            raise Problem("على هذا الزبون دين مفتوح. سجّل الدفعة أو احذف الفواتير أولاً.")
        photos = [row["photo"] for row in connection.execute("SELECT photo FROM invoices WHERE customer_id=? AND photo IS NOT NULL", (customer_id,))]
        connection.execute("DELETE FROM customers WHERE id=?", (customer_id,))
    for name in photos:
        store.remove_photo(g.shop["id"], name)
    return jsonify(ok=True)


@app.post("/api/invoices")
def add_invoice():
    token = token_from(request.form.get("token"))
    currency = currency_from(request.form.get("currency"), g.shop["currency"])
    amount = units(request.form.get("amount"), currency)
    if not amount:
        raise Problem("المبلغ غير صحيح.")
    customer_id = request.form.get("customer_id", type=int)
    name = clean_name(request.form.get("name"))
    tel = store.customer_tel(request.form.get("tel"), request.form.get("cc"))
    if not customer_id and not name:
        raise Problem("اختر الزبون أو اكتب اسمه.")
    with db() as connection:
        known = connection.execute("SELECT customer_id FROM invoices WHERE shop_id=? AND token=?", (g.shop["id"], token)).fetchone()
    photo, photo_note = None, None
    upload = request.files.get("photo")
    if upload and not known:
        if store.room_for_photos():
            try:
                photo = store.save_photo(g.shop["id"], upload.read())
            except ValueError:
                raise Problem("الصورة غير صالحة. صوّر الفاتورة مرة أخرى.")
        else:
            photo_note = "حُفظ الدين بدون الصورة: مساحة الصور امتلأت. أبلغ RT Studio."
    try:
        with db(write=True) as connection:
            known = connection.execute("SELECT customer_id FROM invoices WHERE shop_id=? AND token=?", (g.shop["id"], token)).fetchone()
            if known:  # sent twice because the network dropped: saved once
                customer_id = known["customer_id"]
                if photo:
                    store.remove_photo(g.shop["id"], photo)
            else:
                if customer_id:
                    customer_or_404(connection, customer_id)
                else:
                    if connection.execute("SELECT 1 FROM customers WHERE shop_id=? AND norm=?", (g.shop["id"], norm(name))).fetchone():
                        raise Problem("يوجد زبون بهذا الاسم. اختره من القائمة، أو أضف كلمة تميّز الشخص الآخر.", 409)
                    customer_id = connection.execute("INSERT INTO customers(shop_id,name,norm,tel,created_at) VALUES(?,?,?,?,?)",
                                                     (g.shop["id"], name, norm(name), tel or "", stamp())).lastrowid
                connection.execute("INSERT INTO invoices(shop_id,customer_id,amount,currency,photo,token,created_at,created_by) VALUES(?,?,?,?,?,?,?,?)",
                                   (g.shop["id"], customer_id, amount, currency, photo, token, stamp(), g.user["id"]))
            invoice_id = connection.execute("SELECT id FROM invoices WHERE shop_id=? AND token=?", (g.shop["id"], token)).fetchone()["id"]
            result = customer_json(connection, customer_or_404(connection, customer_id))
    except BaseException:
        if photo:
            store.remove_photo(g.shop["id"], photo)
        raise
    note = photo_note or ("رقم الجوال غير صحيح ولم يُحفظ. أضفه من صفحة الزبون." if tel is None else None)
    return jsonify(ok=True, customer=result, invoice_id=invoice_id, note=note)


def may_change(row):
    """Payments, changes and removals need the owner's permission; anyone may take back what they just added themselves."""
    fresh = row["created_by"] == g.user["id"] and store.now() - store.parse(row["created_at"]) < timedelta(minutes=10)
    if not fresh:
        need_money_right()


@app.post("/api/invoices/<int:invoice_id>")
def edit_invoice(invoice_id):
    data = body()
    with db(write=True) as connection:
        row = invoice_or_404(connection, invoice_id)
        may_change(row)
        currency = currency_from(data.get("currency"), row["currency"])
        amount = units(data.get("amount"), currency)
        if not amount:
            raise Problem("المبلغ غير صحيح.")
        if currency != row["currency"] and row["paid"]:
            raise Problem("سُجّلت دفعة على هذه الفاتورة، فلا تتغير عملتها. ألغِ الدفعة أولاً.")
        if row["deleted_at"] or row["settled_at"]:
            raise Problem("هذه الفاتورة مغلقة.")
        if amount <= row["paid"]:
            raise Problem(f"دُفع من هذه الفاتورة {money(row['paid'], currency)}. المبلغ يجب أن يكون أكبر.")
        connection.execute("UPDATE invoices SET amount=?,currency=? WHERE id=?", (amount, currency, invoice_id))
        return jsonify(ok=True, customer=customer_json(connection, customer_or_404(connection, row["customer_id"])))


@app.post("/api/invoices/<int:invoice_id>/<any(delete,restore):action>")
def remove_invoice(invoice_id, action):
    with db(write=True) as connection:
        row = invoice_or_404(connection, invoice_id)
        may_change(row)
        if action == "delete" and row["paid"]:
            raise Problem("سُجّلت دفعة على هذه الفاتورة. ألغِ الدفعة أولاً.")
        connection.execute("UPDATE invoices SET deleted_at=? WHERE id=?", (stamp() if action == "delete" else None, invoice_id))
        return jsonify(ok=True, customer=customer_json(connection, customer_or_404(connection, row["customer_id"])))


@app.post("/api/customers/<int:customer_id>/pay")
def add_payment(customer_id):
    need_money_right()
    data = body()
    token, currency = token_from(data.get("token")), currency_from(data.get("currency"), g.shop["currency"])
    amount = units(data.get("amount"), currency)
    # Paid in another currency: the shop says both what it received and what goes off the debt. Nothing is converted here.
    got_currency = currency_from(data.get("got_currency"), currency)
    got = units(data.get("got_amount"), got_currency) if got_currency != currency else None
    if not amount or (got_currency != currency and not got):
        raise Problem("اكتب مبلغ الدفعة.")
    with db(write=True) as connection:
        customer_or_404(connection, customer_id)
        payment = connection.execute("SELECT id FROM payments WHERE shop_id=? AND token=?", (g.shop["id"], token)).fetchone()
        if not payment:
            invoices = connection.execute(f"SELECT * FROM invoices WHERE customer_id=? AND currency=? AND {OPEN_DEBT} ORDER BY created_at,id", (customer_id, currency)).fetchall()
            owed = sum(row["amount"] - row["paid"] for row in invoices)
            if amount > owed:
                raise Problem(f"المبلغ أكبر من الدين ({money(owed, currency)}).")
            payment_id = connection.execute("INSERT INTO payments(shop_id,customer_id,amount,currency,got_amount,got_currency,token,created_at,created_by) VALUES(?,?,?,?,?,?,?,?,?)",
                                            (g.shop["id"], customer_id, amount, currency, got, got_currency if got else None, token, stamp(), g.user["id"])).lastrowid
            left = amount
            for row in invoices:  # oldest first
                part = min(left, row["amount"] - row["paid"])
                if not part:
                    break
                connection.execute("INSERT INTO allocations(payment_id,invoice_id,amount) VALUES(?,?,?)", (payment_id, row["id"], part))
                connection.execute("UPDATE invoices SET paid=paid+?,settled_at=CASE WHEN paid+?=amount THEN ? END WHERE id=?", (part, part, stamp(), row["id"]))
                left -= part
        else:
            payment_id = payment["id"]
        return jsonify(ok=True, payment_id=payment_id, customer=customer_json(connection, customer_or_404(connection, customer_id)))


@app.post("/api/payments/<int:payment_id>/undo")
def undo_payment(payment_id):
    need_money_right()
    with db(write=True) as connection:
        payment = connection.execute("SELECT * FROM payments WHERE id=? AND shop_id=?", (payment_id, g.shop["id"])).fetchone()
        if not payment:
            raise Problem("هذه الدفعة غير موجودة.", 404)
        if not payment["undone_at"]:
            for part in connection.execute("SELECT * FROM allocations WHERE payment_id=?", (payment_id,)).fetchall():
                connection.execute("UPDATE invoices SET paid=paid-?,settled_at=NULL WHERE id=?", (part["amount"], part["invoice_id"]))
            connection.execute("DELETE FROM allocations WHERE payment_id=?", (payment_id,))
            connection.execute("UPDATE payments SET undone_at=? WHERE id=?", (stamp(), payment_id))
        return jsonify(ok=True, customer=customer_json(connection, customer_or_404(connection, payment["customer_id"])))


@app.get("/photo/<int:invoice_id>")
def photo(invoice_id):
    with db() as connection:
        row = connection.execute("SELECT photo FROM invoices WHERE id=? AND shop_id=?", (invoice_id, g.shop["id"])).fetchone()
    path = store.photo_path(g.shop["id"], row["photo"], "small" in request.args) if row and row["photo"] else None
    if not path or not path.is_file():
        abort(404)
    response = send_file(path, mimetype="image/webp")
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


@app.get("/export.xlsx")
def export():
    from openpyxl import Workbook
    from openpyxl.styles import Font
    safe = lambda text: "'" + text if text[:1] in "=+-@\t\r" else text  # never runs as a formula
    with db() as connection:
        rows = connection.execute(
            f"""SELECT c.name,c.tel,i.amount,i.paid,i.created_at,i.currency FROM invoices i JOIN customers c ON c.id=i.customer_id
                WHERE i.shop_id=? AND i.settled_at IS NULL AND i.deleted_at IS NULL ORDER BY c.name,i.created_at""", (g.shop["id"],)).fetchall()
    part = lambda row: 10 ** store.CURRENCIES[row["currency"]][2]
    people, sums = {}, {}
    for row in rows:
        left = (row["amount"] - row["paid"]) / part(row)
        entry = people.setdefault((row["name"], row["currency"]), [row["tel"], 0, 0])
        entry[1] += 1
        entry[2] = round(entry[2] + left, 3)
        sums[row["currency"]] = round(sums.get(row["currency"], 0) + left, 3)
    book = Workbook()
    sheet, detail = book.active, book.create_sheet("الفواتير")
    sheet.title = "الديون"
    sheet.append(["الزبون", "الجوال", "عدد الفواتير", "مجموع الدين", "العملة"])
    for (name, currency), (tel, count, owed) in sorted(people.items(), key=lambda item: (list(store.CURRENCIES).index(item[0][1]), -item[1][2])):
        sheet.append([safe(name), tel, count, owed, store.CURRENCIES[currency][0]])
    for currency in store.CURRENCIES:
        if currency in sums:
            sheet.append(["المجموع", "", sum(row["currency"] == currency for row in rows), sums[currency], store.CURRENCIES[currency][0]])
    detail.append(["الزبون", "التاريخ", "المبلغ", "دُفع منه", "الباقي", "العملة"])
    for row in rows:
        detail.append([safe(row["name"]), row["created_at"][:10], row["amount"] / part(row), row["paid"] / part(row), (row["amount"] - row["paid"]) / part(row), store.CURRENCIES[row["currency"]][0]])
    for page in (sheet, detail):
        page.sheet_view.rightToLeft = True
        for cell in page[1]:
            cell.font = Font(bold=True)
        for letter, width in zip("ABCDEF", (28, 18, 14, 14, 14, 14)):
            page.column_dimensions[letter].width = width
    out = io.BytesIO()
    book.save(out)
    out.seek(0)
    return send_file(out, as_attachment=True, download_name=f"DebtFlex-{stamp()[:10]}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------- installing on the phone ----------
@app.get("/manifest.webmanifest")
def manifest():
    base = url_for("home")
    icon = lambda size, purpose: {"src": url_for("static", filename=f"icons/wallet-{size}.png"), "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}
    response = jsonify(name="DebtFlex", short_name="DebtFlex", id=base, start_url=base, scope=base, display="standalone", lang="ar", dir="rtl",
                       background_color="#0f1b3d", theme_color="#0f1b3d", icons=[icon(192, "any"), icon(512, "any"), icon(512, "maskable")])
    response.mimetype = "application/manifest+json"
    return response


@app.get("/sw.js")
def service_worker():
    response = send_from_directory(app.static_folder, "sw.js", mimetype="text/javascript")
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/health")
def health():
    return jsonify(ok=True, app="DebtFlex")


store.init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8530")))
