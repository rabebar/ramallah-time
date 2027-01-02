"""LajnaFlex buildings, their subscriptions and what they paid. RT Studio's admin panel only."""
from datetime import date, timedelta
from urllib.parse import quote

from flask import Blueprint, abort, flash, redirect, request, session, url_for
from werkzeug.security import generate_password_hash

from debtflex.store import clean_name, local_phone, new_password, now, stamp
from lajnaflex import store
from lajnaflex.store import db

admin_bp = Blueprint("lajnaflex_admin", __name__)
METHODS = ["نقدي", "تحويل بنكي", "محفظة إلكترونية", "أخرى"]
START_DAYS = {store.TRIAL_DAYS: "أسبوع"}
LOGIN_URL = "https://rtstudio.store/lajna/login"


@admin_bp.before_request
def superadmin_only():
    if not session.get("is_superadmin"):
        abort(403)


def back():
    return redirect(url_for("super_admin") + "#lajnaflex")


def day(value):
    return f"{int(value[8:10])}/{int(value[5:7])}/{value[:4]}"


def ready_message(name, owner, text, title):
    """Shown once on the next page, with a WhatsApp button."""
    session["lajnaflex_message"] = {"title": title, "text": text, "link": f"https://wa.me/{owner['cc']}{owner['phone']}?text={quote(text)}"}


def superadmin_context():
    if not session.get("is_superadmin"):
        return {}
    today = now().date()
    with db() as c:
        shops = [dict(row) for row in c.execute(
            """SELECT s.*,u.full_name owner,u.phone,u.cc ucc,
                      (SELECT COUNT(*) FROM flats f WHERE f.building_id=s.id) flats,
                      (SELECT COUNT(*) FROM users v WHERE v.building_id=s.id AND v.role='viewer') viewers,
                      (SELECT COUNT(*) FROM payments p WHERE p.building_id=s.id AND p.deleted_at IS NULL) payments,
                      (SELECT MAX(at) FROM log l WHERE l.building_id=s.id) last_work,
                      (SELECT SUM(amount) FROM income p WHERE p.building_id=s.id) paid
               FROM buildings s LEFT JOIN users u ON u.id=(SELECT MIN(id) FROM users WHERE building_id=s.id AND role='admin') ORDER BY s.id DESC""")]
        claims = [dict(row) for row in c.execute(
            "SELECT x.*,s.name FROM claims x JOIN buildings s ON s.id=x.building_id WHERE x.status='waiting' ORDER BY x.id")]
        income = [dict(row) for row in c.execute("SELECT * FROM income ORDER BY paid_on DESC,id DESC")]
    for shop in shops:
        shop["state"] = "suspended" if shop["status"] == "suspended" else "expired" if not store.is_open(shop) else "trial" if shop["trial"] else "active"
        shop["days"] = (date.fromisoformat(shop["ends_at"][:10]) - today).days
    for claim in claims:
        claim["code"], claim["plan"] = store.transfer_code(claim["building_id"]), store.PLAN_NAMES[claim["months"]]
    for row in income:
        row["plan"] = store.PLAN_NAMES.get(row["months"], "خدمة إضافية")
    return {"lj_shops": shops, "lj_claims": claims, "lj_income": income, "lj_prices": store.PRICES, "lj_plans": store.PLAN_NAMES, "lj_methods": METHODS,
            "lj_day": day, "lj_today": today.isoformat(), "lj_starts": START_DAYS, "lj_message": session.pop("lajnaflex_message", None),
            "lj_photos": round(store.photos_size() / 1048576, 1), "lj_photo_limit": store.PHOTO_LIMIT_BYTES // 1048576,
            "lj_total": sum(row["amount"] for row in income),
            "lj_month": sum(row["amount"] for row in income if row["paid_on"][:7] == today.isoformat()[:7])}


def get_shop(c, shop_id):
    row = c.execute("SELECT * FROM buildings WHERE id=?", (shop_id,)).fetchone()
    if not row:
        abort(404)
    return row


def add_income(c, shop, months, amount, method, note="", paid_on=None):
    c.execute("INSERT INTO income(building_id,building_name,months,amount,method,note,paid_on) VALUES(?,?,?,?,?,?,?)",
              (shop["id"], shop["name"], months, amount, method if method in METHODS else METHODS[0], note[:200], paid_on or stamp()[:10]))


@admin_bp.post("/superadmin/lajnaflex/shops")
def create():
    name, owner = clean_name(request.form.get("shop_name")), clean_name(request.form.get("full_name"))
    phone, days = local_phone(request.form.get("phone")), request.form.get("days", type=int)
    cc = "972" if request.form.get("cc") == "972" else "970"
    if not name or not owner or not phone or days not in START_DAYS:
        flash("أكمل البيانات: اسم العمارة واسم المسؤول ورقم جوال صحيح.", "error")
        return back()
    password = new_password()
    with db(write=True) as c:
        if c.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
            flash("رقم الجوال مسجّل لحساب لجنة فليكس موجود. ابحث عنه بالجدول.", "error")
            return back()
        building_id = c.execute("INSERT INTO buildings(name,cc,start,created_at,ends_at) VALUES(?,?,?,?,?)",
                                (name, cc, stamp()[:7], stamp(), stamp(now() + timedelta(days=days)))).lastrowid
        c.execute("INSERT INTO users(building_id,full_name,phone,cc,password_hash,role,created_at) VALUES(?,?,?,?,?,'admin',?)",
                  (building_id, owner, phone, cc, generate_password_hash(password), stamp()))
    ready_message(name, {"cc": cc, "phone": phone},
                  f"مرحبا {owner}، حساب «{name}» على لجنة فليكس صار جاهز.\nمعك {START_DAYS[days]} تجربة مجانية كاملة وبدون أي التزام.\n"
                  f"رابط الدخول: {LOGIN_URL}\nرقم الجوال: 0{phone}\nكلمة المرور: {password}\nبتقدر تغيّر كلمة المرور من «اللجنة».", f"حساب «{name}» جاهز")
    return back()


@admin_bp.post("/superadmin/lajnaflex/shops/<int:shop_id>/<any(activate,trial,suspend,resume,password,delete):action>")
def manage(shop_id, action):
    with db(write=True) as c:
        shop = get_shop(c, shop_id)
        owner = store.admin_of(c, shop_id)
        name = shop["name"]
        if action == "activate":
            months = request.form.get("months", type=int)
            if months not in store.PRICES:
                flash("اختر مدة الاشتراك.", "error")
                return back()
            end = store.extend(c, shop_id, months)
            if request.form.get("paid") == "1":
                add_income(c, shop, months, store.PRICES[months], request.form.get("method"))
            ready_message(name, owner, f"مرحبا، اشتراك «{name}» على لجنة فليكس صار فعّال لحد {day(end)}. شكرا إلكم، وإذا احتجتم أي إشي إحنا موجودين.",
                          f"تفعّل «{name}» لحد {day(end)}")
        elif action == "trial":
            days = request.form.get("days", type=int)
            if not shop["trial"] or days not in START_DAYS:
                flash("هاي العمارة مشتركة، والتجربة للعمارات اللي لسه ما اشتركت.", "error")
                return back()
            c.execute("UPDATE buildings SET status='active',ends_at=? WHERE id=?", (stamp(now() + timedelta(days=days)), shop_id))
            flash(f"تجربة «{name}» صارت {START_DAYS[days]} من اليوم.", "success")
        elif action in ("suspend", "resume"):
            c.execute("UPDATE buildings SET status=? WHERE id=?", ("suspended" if action == "suspend" else "active", shop_id))
            flash(f"توقف حساب «{name}». بيشوف بياناته وما بيسجّل." if action == "suspend" else f"رجع حساب «{name}» يشتغل.", "success")
        elif action == "password":
            password = new_password()
            c.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), owner["id"]))
            c.execute("DELETE FROM login_failures WHERE key=?", (owner["phone"],))
            ready_message(name, owner, f"مرحبا، هاي كلمة مرور جديدة لحساب «{name}» على لجنة فليكس:\n{password}\nرابط الدخول: {LOGIN_URL}\nرقم الجوال: 0{owner['phone']}\n"
                                       "بتقدر تغيّرها من «اللجنة».", f"كلمة مرور جديدة لـ «{name}»: {password}")
        else:
            store.delete_building(c, shop_id)
            flash(f"انحذف حساب «{name}» نهائياً مع كل بياناته وصوره.", "success")
    if action == "delete":
        store.delete_photos(shop_id)
    return back()


@admin_bp.post("/superadmin/lajnaflex/claims/<int:claim_id>/<any(confirm,reject):decision>")
def decide(claim_id, decision):
    """Confirm only after seeing the money in the bank account: this turns the subscription on."""
    with db(write=True) as c:
        claim = c.execute("SELECT * FROM claims WHERE id=? AND status='waiting'", (claim_id,)).fetchone()
        if not claim:
            flash("هاي الدفعة تقررت من قبل.", "error")
            return back()
        shop, owner = get_shop(c, claim["building_id"]), store.admin_of(c, claim["building_id"])
        c.execute("UPDATE claims SET status=?,decided_at=? WHERE id=?", ("confirmed" if decision == "confirm" else "rejected", stamp(), claim_id))
        name, amount = shop["name"], claim["amount"]
        if decision == "confirm":
            end = store.extend(c, shop["id"], claim["months"])
            add_income(c, shop, claim["months"], amount, METHODS[1])
            ready_message(name, owner, f"مرحبا، وصلنا المبلغ {amount} شيقل، واشتراك «{name}» على لجنة فليكس صار فعّال لحد {day(end)}. شكرا إلكم، وإذا احتجتم أي إشي إحنا موجودين.",
                          f"تفعّل «{name}» لحد {day(end)}، وتسجّل {amount} ₪")
        else:
            ready_message(name, owner, f"مرحبا، بخصوص اشتراك «{name}» على لجنة فليكس: لسه ما وصلنا تحويل {amount} شيقل. لو سمحت شيّك على تطبيق البنك إذا التحويل تم، وابعتلنا التفاصيل.",
                          f"مبلغ «{name}» ما وصل، والاشتراك ما تغيّر")
    return back()


@admin_bp.post("/superadmin/lajnaflex/income")
def record_income():
    amount, paid_on = request.form.get("amount", type=int), request.form.get("paid_on") or stamp()[:10]
    try:
        good_day = date.fromisoformat(paid_on) <= now().date()
    except ValueError:
        good_day = False
    if not amount or not 0 < amount <= 100000 or not good_day:
        flash("تحقق من المبلغ والتاريخ.", "error")
        return back()
    with db(write=True) as c:
        shop = get_shop(c, request.form.get("shop_id", type=int))
        add_income(c, shop, None, amount, request.form.get("method"), clean_name(request.form.get("note"), 200), paid_on)
    flash(f"تسجّل {amount} ₪ من «{shop['name']}». مدة الاشتراك ما تغيّرت.", "success")
    return back()


@admin_bp.post("/superadmin/lajnaflex/income/<int:income_id>/delete")
def delete_income(income_id):
    with db(write=True) as c:
        c.execute("DELETE FROM income WHERE id=?", (income_id,))
    flash("انحذفت الدفعة من الحسابات. مدة الاشتراك ما تغيّرت.", "success")
    return back()
