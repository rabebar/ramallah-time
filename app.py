"""
RT Studio — platform core.

Products served by this app:
- Kids World (عالم الأطفال): educational books (PDF) and apps for children — kids_world.py
- FLEX for laundries — mounted under /flex (flex_dryclean)
- DebtFlex for shops' debts — mounted under /debtflex (debtflex)
- LajnaFlex for building committees — mounted under /lajna (lajnaflex)
- Al-Mizan — mizan_app.py
- Custom websites service page
Plus the public homepage and the super admin panel.
"""

import os
import posixpath
import logging
import re
import threading
import secrets
import urllib.parse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from xml.sax.saxutils import escape

from flask import Flask, abort, render_template, request, redirect, session, url_for, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

from database import get_db_connection

logging.basicConfig(level=logging.INFO)

app = Flask(__name__)
from mizan_app import register_mizan
register_mizan(app)

import kids_world
app.register_blueprint(kids_world.kids_bp)
import visits
app.register_blueprint(visits.visits_bp)
import contacts
app.register_blueprint(contacts.contacts_bp)
import flex_agents
app.register_blueprint(flex_agents.agents_bp)
import flex_billing
from flex_dryclean import pricing
app.register_blueprint(flex_billing.billing_bp)
from debtflex import admin as debtflex_admin
app.register_blueprint(debtflex_admin.admin_bp)
from lajnaflex import admin as lajnaflex_admin
app.register_blueprint(lajnaflex_admin.admin_bp)
import stats_api  # صفحة الإحصائيات للقراءة فقط: /stats/<STATS_TOKEN>
app.register_blueprint(stats_api.stats_bp)

PALESTINE_TIMEZONE = ZoneInfo("Asia/Hebron")


@app.template_filter("palestine_time")
def palestine_time(value, fmt="%Y-%m-%d %H:%M"):
    """Display database UTC timestamps in Palestine local time."""
    if not value:
        return "—"
    utc_value = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return utc_value.astimezone(PALESTINE_TIMEZONE).strftime(fmt)


# Config
IS_PRODUCTION = bool(os.environ.get('RENDER'))


def required_runtime_secret(name):
    value = (os.environ.get(name) or '').strip()
    if value:
        return value
    if IS_PRODUCTION:
        raise RuntimeError(f"{name} must be configured in the production environment")
    logging.warning("%s is not configured; using an ephemeral local-development value", name)
    return secrets.token_urlsafe(48)


app.secret_key = required_runtime_secret('SECRET_KEY')
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    SESSION_COOKIE_SAMESITE='Lax',
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
    MAX_CONTENT_LENGTH=120 * 1024 * 1024,
)

# FLEX runs as an isolated application under the same Render service.
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from flex_dryclean.app import (
    CURRENCIES as FLEX_CURRENCIES, PHONE_PREFIXES as FLEX_PHONE_PREFIXES, app as flex_app, create_business_account,
    CURRENCY_TIMEZONE as FLEX_TIMEZONES, db as flex_db, delete_business_account, normalized_phone, reset_owner_password,
    temporary_password,
)
from flex_dryclean.demo_data import DEMO_MARK, clear_demo, fill_demo
# So does DebtFlex, with its own database, accounts and cookie.
from debtflex.app import app as debtflex_app
# LajnaFlex, for building committees: its own database, accounts and cookie too.
from lajnaflex.app import app as lajnaflex_app
app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {"/flex": flex_app, "/debtflex": debtflex_app, "/lajna": lajnaflex_app})

MASTER_PASSWORD = required_runtime_secret('MASTER_PASSWORD')

ADMIN_CSRF_SESSION = 'superadmin_csrf'
ADMIN_SESSION_VERSION = 'superadmin_session_version'
ADMIN_PASSWORD_HASH_SETTING = 'superadmin_password_hash'
ADMIN_PASSWORD_VERSION_SETTING = 'superadmin_password_version'
ADMIN_PASSWORD_CHANGED_AT_SETTING = 'superadmin_password_changed_at'
ADMIN_LOGIN_WINDOW = timedelta(minutes=15)
ADMIN_LOGIN_MAX_ATTEMPTS = 5
_admin_login_attempts = defaultdict(list)
_admin_login_attempts_lock = threading.Lock()


ADMIN_LOGIN_GLOBAL_MAX = 40  # all addresses together, per ADMIN_LOGIN_GLOBAL_WINDOW
ADMIN_LOGIN_GLOBAL_WINDOW = timedelta(hours=1)
_ADMIN_GLOBAL_KEY = '__all__'


def request_ip_address():
    # Cloudflare (in front of Render) sets CF-Connecting-IP itself. The first X-Forwarded-For
    # entry is whatever the visitor typed, so it is never trusted.
    return (request.headers.get('CF-Connecting-IP') or request.remote_addr or 'unknown')[:100]


def admin_csrf_token():
    token = session.get(ADMIN_CSRF_SESSION)
    if not token:
        token = secrets.token_urlsafe(32)
        session[ADMIN_CSRF_SESSION] = token
    return token


def admin_login_is_blocked(ip_address):
    now = datetime.utcnow()
    with _admin_login_attempts_lock:
        recent = [stamp for stamp in _admin_login_attempts[ip_address] if stamp >= now - ADMIN_LOGIN_WINDOW]
        _admin_login_attempts[ip_address] = recent
        everyone = [stamp for stamp in _admin_login_attempts[_ADMIN_GLOBAL_KEY] if stamp >= now - ADMIN_LOGIN_GLOBAL_WINDOW]
        _admin_login_attempts[_ADMIN_GLOBAL_KEY] = everyone
        return len(recent) >= ADMIN_LOGIN_MAX_ATTEMPTS or len(everyone) >= ADMIN_LOGIN_GLOBAL_MAX


def record_admin_login_failure(ip_address):
    with _admin_login_attempts_lock:
        _admin_login_attempts[ip_address].append(datetime.utcnow())
        _admin_login_attempts[_ADMIN_GLOBAL_KEY].append(datetime.utcnow())


def clear_admin_login_failures(ip_address):
    with _admin_login_attempts_lock:
        _admin_login_attempts.pop(ip_address, None)


def superadmin_password_version():
    from database import get_app_setting
    try:
        return max(1, int(get_app_setting(ADMIN_PASSWORD_VERSION_SETTING, '1') or 1))
    except (TypeError, ValueError):
        return 1


def verify_superadmin_password(password):
    from database import get_app_setting
    stored_hash = get_app_setting(ADMIN_PASSWORD_HASH_SETTING, '') or ''
    if stored_hash:
        try:
            return check_password_hash(stored_hash, password)
        except (TypeError, ValueError):
            logging.error("Stored superadmin password hash is invalid")
            return False
    return secrets.compare_digest(password, MASTER_PASSWORD)


@app.context_processor
def inject_security_vars():
    if request.path.startswith('/superadmin') or session.get('is_superadmin'):
        return {'admin_csrf_token': admin_csrf_token()}
    return {'admin_csrf_token': ''}


@app.before_request
def protect_admin_requests():
    clean_path = posixpath.normpath('/' + request.path.lstrip('/'))
    if '.flex_private' in clean_path or clean_path.endswith(('.db', '.db-wal', '.db-shm', '.sqlite')):
        abort(404)

    if session.get('is_superadmin') and request.path.startswith('/superadmin'):
        expected_version = superadmin_password_version()
        if session.get(ADMIN_SESSION_VERSION) != expected_version:
            session.clear()
            return redirect(url_for('super_admin_login', session_expired='1'))

    if request.method == 'POST' and request.path.startswith('/superadmin'):
        supplied = request.form.get('_csrf_token') or request.headers.get('X-CSRF-Token', '')
        expected = session.get(ADMIN_CSRF_SESSION, '')
        if not supplied or not expected or not secrets.compare_digest(str(supplied), str(expected)):
            abort(403)


@app.after_request
def apply_security_headers(response):
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    if IS_PRODUCTION:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=15552000')
    return response


PAYMENT_SETTING_KEYS = [
    'payment_account_name',
    'payment_wallet_name',
    'payment_wallet_number',
    'payment_bank_name',
    'payment_iban',
    'payment_note',
]


def get_payment_settings():
    from database import get_app_setting
    defaults = {
        'payment_account_name': 'RT Studio',
        'payment_wallet_name': '',
        'payment_wallet_number': '',
        'payment_bank_name': '',
        'payment_iban': '',
        'payment_note': 'بعد التحويل، أرسل صورة الإيصال على واتساب وسيتم تأكيد طلبك بعد المراجعة.',
    }
    return {key: get_app_setting(key, defaults[key]) for key in PAYMENT_SETTING_KEYS}


# =========================
# Public pages
# =========================
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('landing'))


@app.route('/')
def landing():
    return render_template('join.html', show_details=False)


@app.route('/join')
def join():
    return redirect(url_for('landing') + '#products', code=302)


# One page that gathers every link, for the bio on TikTok.
TIKTOK_URL = 'https://www.tiktok.com/@rtstudio.store'
FACEBOOK_URL = 'https://www.facebook.com/profile.php?id=61598036068910'


@app.route('/links')
def links_page():
    return render_template('links.html', tiktok=TIKTOK_URL, facebook=FACEBOOK_URL)


def render_public_product(product, lang):
    paths = {
        'flex': {'ar': '/products/flex', 'en': '/en/products/flex'},
        'debtflex': {'ar': '/products/debtflex', 'en': '/en/products/debtflex'},
        'lajnaflex': {'ar': '/products/lajnaflex', 'en': '/en/products/lajnaflex'},
        'custom': {'ar': '/services/custom-websites', 'en': '/en/services/custom-websites'},
    }
    return render_template(
        'product_landing.html',
        product=product,
        lang=lang,
        canonical_url=paths[product][lang],
        switch_url=paths[product]['ar' if lang == 'en' else 'en'],
        alternate_url=paths[product]['en' if lang == 'ar' else 'ar'],
    )


@app.route('/products/flex', defaults={'lang': 'ar'})
@app.route('/en/products/flex', defaults={'lang': 'en'})
def flex_product(lang):
    return render_public_product('flex', lang)


@app.route('/products/debtflex', defaults={'lang': 'ar'})
@app.route('/en/products/debtflex', defaults={'lang': 'en'})
def debtflex_product(lang):
    return render_public_product('debtflex', lang)


@app.route('/products/lajnaflex', defaults={'lang': 'ar'})
@app.route('/en/products/lajnaflex', defaults={'lang': 'en'})
def lajnaflex_product(lang):
    return render_public_product('lajnaflex', lang)


@app.route('/services/custom-websites', defaults={'lang': 'ar'})
@app.route('/en/services/custom-websites', defaults={'lang': 'en'})
def custom_websites_product(lang):
    return render_public_product('custom', lang)


# =========================
# Super admin
# =========================
@app.route('/superadmin')
def super_admin():
    if not session.get('is_superadmin'):
        return redirect(url_for('super_admin_login'))

    from database import get_app_setting
    admin_password_changed_at = None
    admin_password_changed_raw = get_app_setting(ADMIN_PASSWORD_CHANGED_AT_SETTING, '')
    if admin_password_changed_raw:
        try:
            admin_password_changed_at = datetime.fromisoformat(admin_password_changed_raw)
        except ValueError:
            logging.warning("Invalid stored superadmin password change timestamp")

    with flex_db() as flex_connection:
        flex_accounts = [dict(row) for row in flex_connection.execute(
            """SELECT b.*,u.full_name owner_name,u.phone login_phone,
                      (SELECT COUNT(*) FROM customers c WHERE c.business_id=b.id AND c.notes=?) demo_customers,
                      (SELECT COUNT(*) FROM customers c WHERE c.business_id=b.id AND COALESCE(c.notes,'')!=?) real_customers,
                      (SELECT COUNT(*) FROM orders o JOIN customers c ON c.id=o.customer_id
                       WHERE o.business_id=b.id AND COALESCE(c.notes,'')!=?) real_orders,
                      (SELECT MAX(o.created_at) FROM orders o JOIN customers c ON c.id=o.customer_id
                       WHERE o.business_id=b.id AND COALESCE(c.notes,'')!=?) last_order_at
               FROM businesses b
               LEFT JOIN users u ON u.business_id=b.id AND u.role='owner'
               ORDER BY b.created_at DESC""", (DEMO_MARK,) * 4
        ).fetchall()]
    flex_today = datetime.now(timezone(timedelta(hours=2))).date()
    for flex_account in flex_accounts:
        try:
            flex_end = datetime.fromisoformat(str(flex_account.get('subscription_end') or '')[:10]).date()
            flex_account['days_left'] = (flex_end - flex_today).days
        except ValueError:
            flex_account['days_left'] = None
        flex_billing.account_prices(flex_account)

    return render_template('superadmin.html',
                           visit_stats=visits.summary(),
                           flex_accounts=flex_accounts,
                           flex_currencies=FLEX_CURRENCIES,
                           flex_phone_prefixes=FLEX_PHONE_PREFIXES,
                           flex_new_account=session.pop('flex_new_account', None),
                           payment_settings=get_payment_settings(),
                           admin_password_changed_at=admin_password_changed_at,
                           **kids_world.superadmin_context(),
                           **flex_agents.superadmin_context(),
                           **flex_billing.superadmin_context(),
                           **debtflex_admin.superadmin_context(),
                           **lajnaflex_admin.superadmin_context(),
                           **contacts.superadmin_context(),
                           now=datetime.utcnow())


# Free trial choices, in days, and how each is written.
FLEX_TRIALS = {14: 'أسبوعين', 30: 'شهر'}


@app.post('/superadmin/flex/accounts')
def super_admin_create_flex_account():
    if not session.get('is_superadmin'):
        return redirect(url_for('super_admin_login'))
    back = redirect(url_for('super_admin') + '#flex-management')
    name = ' '.join(request.form.get('business_name', '').split())[:120]
    owner = ' '.join(request.form.get('full_name', '').split())[:120]
    phone, local_phone = normalized_phone(request.form.get('phone_prefix'), request.form.get('phone', ''))
    currency = request.form.get('currency')
    if not name or not owner or not 8 <= len(local_phone) <= 12 or currency not in FLEX_CURRENCIES:
        flash('أكمل البيانات: اسم المغسلة واسم صاحبها ورقم هاتف صحيح بدون مقدمة الدولة.', 'error')
        return back
    trial = {'trial': 30, 'trial14': 14}.get(request.form.get('start'), 0)
    prefix = phone[1:-len(local_phone)]
    password = temporary_password()
    with flex_db() as flex_connection:
        flex_connection.execute('BEGIN IMMEDIATE')
        if flex_connection.execute('SELECT 1 FROM users WHERE phone=?', (phone,)).fetchone():
            flash('رقم الهاتف مسجل لحساب FLEX موجود. ابحث عنه في الجدول.', 'error')
            return back
        business_id, _ = create_business_account(flex_connection, name, owner, phone, currency, generate_password_hash(password))
        if trial:
            now = datetime.now()
            flex_connection.execute(
                "UPDATE businesses SET subscription_status='active',subscription_end=?,trial_started_at=? WHERE id=?",
                ((now + timedelta(days=trial)).isoformat(timespec='minutes'), now.isoformat(timespec='minutes'), business_id))
    text = (f"مرحبا {owner}، حساب «{name}» على برنامج FLEX صار جاهز.\n"
            + (f'معك {FLEX_TRIALS[trial]} تجربة مجانية كاملة وبدون أي التزام.\n' if trial else 'بيتفعّل البرنامج بعد إتمام الاشتراك.\n')
            + f"رابط الدخول: https://rtstudio.store/flex/login\nاختار المقدمة: 00{prefix}\nرقم الهاتف: {local_phone}\nكلمة المرور المؤقتة: {password}\n"
            + 'غيّر كلمة المرور أول ما تدخل، من صفحة «بيانات المغسلة».')
    # Shown once on the next page, then gone.
    session['flex_new_account'] = {'name': name, 'phone': phone, 'password': password, 'trial': FLEX_TRIALS.get(trial), 'text': text}
    return back


@app.post('/superadmin/flex/accounts/<int:business_id>/subscription')
def super_admin_update_flex_subscription(business_id):
    if not session.get('is_superadmin'):
        return redirect(url_for('super_admin_login'))
    action = request.form.get('action', 'activate')
    try:
        months = max(1, min(int(request.form.get('months', '3')), 24))
    except (TypeError, ValueError):
        months = 3
    with flex_db() as flex_connection:
        account = flex_connection.execute(
            "SELECT id,name,subscription_end,timezone,currency FROM businesses WHERE id=?", (business_id,)
        ).fetchone()
        if not account:
            flash('حساب FLEX غير موجود.', 'error')
            return redirect(url_for('super_admin') + '#flex-management')
        if action == 'delete':
            account_name = account['name']
            delete_business_account(flex_connection, business_id)
            flash(f"تم حذف حساب FLEX لمغسلة {account_name} نهائيًا مع جميع بياناته.", 'success')
        elif action == 'reset_password':
            temporary = reset_owner_password(flex_connection, business_id)
            if temporary:
                flash(f"كلمة المرور المؤقتة لمغسلة {account['name']}: {temporary} — أرسلها لصاحب المغسلة واطلب منه تغييرها من «بيانات المغسلة».", 'success')
            else:
                flash('لا يوجد مستخدم لهذا الحساب.', 'error')
        elif action == 'suspend':
            flex_connection.execute(
                "UPDATE businesses SET subscription_status='suspended' WHERE id=?", (business_id,)
            )
            flash(f"تم إيقاف تشغيل FLEX لمغسلة {account['name']}.", 'success')
        elif action == 'demo_fill':
            currency = account['currency'] if account['currency'] in FLEX_CURRENCIES else 'ILS'
            customers, orders = fill_demo(flex_connection, business_id, account['timezone'] or FLEX_TIMEZONES[currency],
                                          FLEX_CURRENCIES[currency]['decimals'])
            flash(f"تمت تعبئة حساب {account['name']} ببيانات وهمية: {customers} زبائن و{orders} طلبات.", 'success')
        elif action == 'demo_clear':
            clear_demo(flex_connection, business_id)
            flash(f"تم مسح البيانات الوهمية من حساب {account['name']}. البيانات الحقيقية لم تتغير.", 'success')
        elif action == 'to_trial':
            # Given the wrong period by mistake (paid or a longer trial): make it a two-week trial that starts now.
            now = datetime.now()
            changed = flex_connection.execute(
                """UPDATE businesses SET setup_paid=0,subscription_end=?,trial_started_at=COALESCE(trial_started_at,?)
                   WHERE id=? AND subscription_status='active'""",
                ((now + timedelta(days=14)).isoformat(timespec='minutes'), now.isoformat(timespec='minutes'), business_id),
            ).rowcount
            if changed:
                flash(f"صار حساب {account['name']} تجربة مجانية لمدة 14 يوم من اليوم.", 'success')
            else:
                flash('هذا الحساب غير مفعّل حالياً، فلا يمكن تحويله.', 'error')
        elif action == 'trial':
            days = 14 if request.form.get('days') == '14' else 30
            started = flex_connection.execute(
                """UPDATE businesses SET subscription_status='active',subscription_end=?,trial_started_at=?
                   WHERE id=? AND setup_paid=0 AND trial_started_at IS NULL""",
                ((datetime.now() + timedelta(days=days)).isoformat(timespec='minutes'),
                 datetime.now().isoformat(timespec='minutes'), business_id),
            ).rowcount
            if started:
                flash(f"بدأت تجربة FLEX المجانية لمغسلة {account['name']} لمدة {days} يوم.", 'success')
            else:
                flash('هذه المغسلة مشتركة أو أخذت التجربة المجانية من قبل.', 'error')
        else:
            currency = pricing.quote(flex_connection, business_id)['currency']
            pricing.extend(flex_connection, business_id, months)
            paid = request.form.get('paid')
            collected = 0
            prices = pricing.PRICES[currency]
            if paid in ('sub', 'both') and months in pricing.MONTHS:
                collected = prices[months]
                flex_billing.record(flex_connection, account, 'sub', collected, months, request.form.get('method'), currency=currency)
                if paid == 'both' and not flex_billing.setup_fee_paid(flex_connection, business_id):
                    flex_billing.record(flex_connection, account, 'setup', prices['setup'], method=request.form.get('method'), currency=currency)
                    collected += prices['setup']
            flash(f"تم تفعيل FLEX لمغسلة {account['name']} لمدة {months} أشهر. "
                  + (f"وتسجّل {pricing.show(collected, currency)} في حسابات الاشتراكات." if collected else 'لم يُسجَّل أي مبلغ.'), 'success')
    return redirect(url_for('super_admin') + '#flex-management')


@app.route('/superadmin/payment-settings', methods=['POST'])
def super_admin_payment_settings():
    if not session.get('is_superadmin'):
        return redirect(url_for('super_admin_login'))

    from database import set_app_setting
    for key in PAYMENT_SETTING_KEYS:
        set_app_setting(key, (request.form.get(key) or '').strip())
    flash("تم حفظ إعدادات مركز الدفع.", "success")
    return redirect(url_for('super_admin'))


@app.post('/superadmin/security/change-password')
def superadmin_change_password():
    if not session.get('is_superadmin'):
        return redirect(url_for('super_admin_login'))

    current_password = request.form.get('current_password') or ''
    new_password = request.form.get('new_password') or ''
    confirm_password = request.form.get('confirm_password') or ''

    if not verify_superadmin_password(current_password):
        flash('كلمة المرور الحالية غير صحيحة.', 'error')
        return redirect(url_for('super_admin') + '#security')
    if new_password != confirm_password:
        flash('تأكيد كلمة المرور الجديدة غير مطابق.', 'error')
        return redirect(url_for('super_admin') + '#security')
    if (
        len(new_password) < 12
        or not any(character.isalpha() for character in new_password)
        or not any(character.isdigit() for character in new_password)
    ):
        flash('استخدم 12 خانة على الأقل، تتضمن حروفًا وأرقامًا.', 'error')
        return redirect(url_for('super_admin') + '#security')
    if verify_superadmin_password(new_password):
        flash('كلمة المرور الجديدة يجب أن تختلف عن الحالية.', 'error')
        return redirect(url_for('super_admin') + '#security')

    new_version = superadmin_password_version() + 1
    security_settings = {
        ADMIN_PASSWORD_HASH_SETTING: generate_password_hash(new_password, method='scrypt'),
        ADMIN_PASSWORD_VERSION_SETTING: str(new_version),
        ADMIN_PASSWORD_CHANGED_AT_SETTING: datetime.now(timezone.utc).isoformat(),
    }
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        for setting_key, setting_value in security_settings.items():
            cursor.execute("""
                INSERT INTO app_settings(setting_key, setting_value, updated_at)
                VALUES(%s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT(setting_key) DO UPDATE SET
                    setting_value=EXCLUDED.setting_value,
                    updated_at=CURRENT_TIMESTAMP
            """, (setting_key, setting_value))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()

    # Flask sessions are signed client-side. Bumping the stored version makes
    # every other existing admin session invalid immediately.
    session.clear()
    return redirect(url_for('super_admin_login', password_changed='1'))


@app.route('/superadmin/login', methods=['GET', 'POST'])
def super_admin_login():
    if request.method == 'POST':
        ip_address = request_ip_address()
        if admin_login_is_blocked(ip_address):
            response = render_template(
                'login.html',
                superadmin=True,
                error='تم حظر محاولات الدخول مؤقتًا. حاول بعد 15 دقيقة.',
            )
            return response, 429, {'Retry-After': '900'}
        supplied_password = request.form.get('password') or ''
        if verify_superadmin_password(supplied_password):
            clear_admin_login_failures(ip_address)
            session.clear()
            session['is_superadmin'] = True
            session[ADMIN_SESSION_VERSION] = superadmin_password_version()
            session[ADMIN_CSRF_SESSION] = secrets.token_urlsafe(32)
            return redirect(url_for('super_admin'))
        record_admin_login_failure(ip_address)
        return render_template(
            'login.html',
            superadmin=True,
            error='بيانات الدخول غير صحيحة.',
        ), 401
    success = None
    if request.args.get('password_changed') == '1':
        success = 'تم تغيير كلمة مرور الإدارة. سجّل الدخول بالكلمة الجديدة.'
    elif request.args.get('session_expired') == '1':
        success = 'انتهت جلسة الإدارة لأسباب أمنية. سجّل الدخول مجددًا.'
    return render_template('login.html', superadmin=True, success=success)


# =========================
# SEO: robots.txt + sitemap
# =========================
@app.route('/robots.txt')
def robots_txt():
    content = """User-agent: *
Allow: /
Disallow: /superadmin
Disallow: /d/

Sitemap: https://rtstudio.store/sitemap.xml
"""
    return content, 200, {'Content-Type': 'text/plain; charset=utf-8'}


# Proves to Google Search Console that the site is his. It has to stay after verification.
@app.route('/google63008b0ba10f4e83.html')
def google_verification():
    return 'google-site-verification: google63008b0ba10f4e83.html', 200, {'Content-Type': 'text/html; charset=utf-8'}


@app.route('/sitemap.xml')
def sitemap_xml():
    urls = [
        'https://rtstudio.store/',
        'https://rtstudio.store/kids-world',
        'https://rtstudio.store/products/flex',
        'https://rtstudio.store/products/debtflex',
        'https://rtstudio.store/products/lajnaflex',
        'https://rtstudio.store/services/custom-websites',
        'https://rtstudio.store/en/products/flex',
        'https://rtstudio.store/en/products/debtflex',
        'https://rtstudio.store/en/products/lajnaflex',
        'https://rtstudio.store/en/services/custom-websites',
    ]
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n'
    xml += '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for url in urls:
        xml += f'  <url><loc>{escape(url)}</loc></url>\n'
    xml += '</urlset>'
    return xml, 200, {'Content-Type': 'application/xml; charset=utf-8'}


# =========================
# Entrypoint
# =========================
if __name__ == '__main__':
    port = int(os.environ.get("PORT", 3000))
    app.run(host='0.0.0.0', port=port, threaded=True)
