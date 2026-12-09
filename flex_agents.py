"""FLEX agents (وكلاء FLEX).

Agents follow up their laundries and send activation requests with a transfer
receipt. They can never activate anything: only the superadmin approves a
request, and approval is what activates or renews the laundry's subscription.

Commission: 20$ flat on the setup fee of a new laundry, plus 35% of every
subscription or renewal of a laundry linked to the agent.
"""
import hashlib
import secrets
from datetime import datetime, timedelta
from functools import wraps

from flask import (Blueprint, Response, abort, flash, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

agents_bp = Blueprint('flex_agents', __name__)

SETUP_PRICE = 61.0
SETUP_COMMISSION = 20.0
COMMISSION_RATE = 0.35
PLANS = {3: 46.0, 6: 91.0, 12: 152.0}
COUNTRIES = ['فلسطين', 'الأردن', 'سوريا', 'الكويت']
RECEIPT_MAX_BYTES = 4 * 1024 * 1024
RECEIPT_TYPES = {'image/jpeg', 'image/png', 'image/webp', 'application/pdf'}
AGENT_CSRF = 'agent_csrf'


def flex_db():
    from flex_dryclean.app import db
    return db()


def ensure_tables():
    with flex_db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS agents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            full_name TEXT NOT NULL,
            phone TEXT NOT NULL UNIQUE,
            country TEXT NOT NULL,
            id_number TEXT,
            password_hash TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS agent_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            business_id INTEGER,
            laundry_name TEXT,
            laundry_phone TEXT,
            months INTEGER NOT NULL,
            amount REAL NOT NULL,
            note TEXT,
            receipt BLOB,
            receipt_type TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            admin_note TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            decided_at TEXT
        );
        CREATE TABLE IF NOT EXISTS agent_commissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id INTEGER NOT NULL,
            request_id INTEGER NOT NULL,
            business_id INTEGER,
            description TEXT NOT NULL,
            paid_amount REAL NOT NULL,
            commission REAL NOT NULL,
            settled INTEGER NOT NULL DEFAULT 0,
            settled_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        cols = {r['name'] for r in c.execute("PRAGMA table_info(businesses)").fetchall()}
        if 'agent_id' not in cols:
            c.execute("ALTER TABLE businesses ADD COLUMN agent_id INTEGER")


@agents_bp.record_once
def _init(state):
    ensure_tables()


def request_amount(kind, months):
    plan = PLANS[months]
    return round(plan + (SETUP_PRICE if kind == 'new' else 0), 2)


def request_commission(kind, months):
    plan = PLANS[months]
    return round(plan * COMMISSION_RATE + (SETUP_COMMISSION if kind == 'new' else 0), 2)


def normalize_phone(raw):
    digits = ''.join(ch for ch in (raw or '') if ch.isdigit())
    if digits.startswith('00'):
        digits = digits[2:]
    return digits


def _fingerprint(password_hash):
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def agent_csrf_token():
    token = session.get(AGENT_CSRF)
    if not token:
        token = secrets.token_urlsafe(24)
        session[AGENT_CSRF] = token
    return token


def check_agent_csrf():
    supplied = request.form.get('_csrf_token', '')
    expected = session.get(AGENT_CSRF, '')
    if not supplied or not expected or not secrets.compare_digest(supplied, expected):
        abort(403)


def current_agent():
    agent_id = session.get('agent_id')
    if not agent_id:
        return None
    with flex_db() as c:
        agent = c.execute("SELECT * FROM agents WHERE id=? AND active=1", (agent_id,)).fetchone()
    if not agent or session.get('agent_pw') != _fingerprint(agent['password_hash']):
        return None
    return agent


def agent_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        agent = current_agent()
        if not agent:
            session.pop('agent_id', None)
            return redirect(url_for('flex_agents.agent_login'))
        return view(agent, *args, **kwargs)
    return wrapped


# ---------------- Agent side ----------------

@agents_bp.get('/agents/login')
def agent_login():
    return render_template('agents_login.html', csrf=agent_csrf_token())


@agents_bp.post('/agents/login')
def agent_login_post():
    check_agent_csrf()
    phone = normalize_phone(request.form.get('phone'))
    password = request.form.get('password', '')
    from flex_dryclean.app import login_locked, record_attempt
    with flex_db() as c:
        key = 'agent:' + phone
        if login_locked(c, key):
            flash('محاولات كثيرة. حاول بعد قليل.', 'error')
            return redirect(url_for('flex_agents.agent_login'))
        agent = c.execute("SELECT * FROM agents WHERE phone=? AND active=1", (phone,)).fetchone()
        if not agent or not check_password_hash(agent['password_hash'], password):
            record_attempt(c, key)
            flash('رقم الهاتف أو كلمة المرور غير صحيحة.', 'error')
            return redirect(url_for('flex_agents.agent_login'))
    session['agent_id'] = agent['id']
    session['agent_pw'] = _fingerprint(agent['password_hash'])
    return redirect(url_for('flex_agents.agent_portal'))


@agents_bp.post('/agents/logout')
def agent_logout():
    check_agent_csrf()
    session.pop('agent_id', None)
    session.pop('agent_pw', None)
    return redirect(url_for('flex_agents.agent_login'))


def _laundry_rows(c, agent_id):
    rows = [dict(r) for r in c.execute(
        "SELECT id,name,phone,subscription_status,subscription_end FROM businesses WHERE agent_id=? ORDER BY name",
        (agent_id,)).fetchall()]
    now = datetime.now()
    for r in rows:
        r['days_left'] = None
        if r['subscription_end']:
            try:
                r['days_left'] = (datetime.fromisoformat(r['subscription_end']) - now).days
            except ValueError:
                pass
    return rows


@agents_bp.get('/agents')
@agent_required
def agent_portal(agent):
    with flex_db() as c:
        laundries = _laundry_rows(c, agent['id'])
        requests_ = [dict(r) for r in c.execute(
            """SELECT r.id,r.kind,r.months,r.amount,r.status,r.admin_note,r.created_at,
                      COALESCE(b.name,r.laundry_name) laundry
               FROM agent_requests r LEFT JOIN businesses b ON b.id=r.business_id
               WHERE r.agent_id=? ORDER BY r.id DESC LIMIT 50""", (agent['id'],)).fetchall()]
        totals = c.execute(
            """SELECT COALESCE(SUM(commission),0) total,
                      COALESCE(SUM(CASE WHEN settled=1 THEN commission END),0) settled
               FROM agent_commissions WHERE agent_id=?""", (agent['id'],)).fetchone()
        commissions = [dict(r) for r in c.execute(
            "SELECT * FROM agent_commissions WHERE agent_id=? ORDER BY id DESC LIMIT 50", (agent['id'],)).fetchall()]
    return render_template('agents_portal.html', agent=agent, laundries=laundries, requests=requests_,
                           total=totals['total'], settled=totals['settled'], commissions=commissions,
                           plans=PLANS, setup_price=SETUP_PRICE, setup_commission=SETUP_COMMISSION,
                           rate=int(COMMISSION_RATE * 100), csrf=agent_csrf_token())


@agents_bp.post('/agents/requests')
@agent_required
def agent_new_request(agent):
    check_agent_csrf()
    kind = request.form.get('kind')
    try:
        months = int(request.form.get('months', '0'))
    except ValueError:
        months = 0
    if kind not in ('new', 'renew') or months not in PLANS:
        flash('اختر نوع الطلب والباقة.', 'error')
        return redirect(url_for('flex_agents.agent_portal'))
    receipt = request.files.get('receipt')
    data = receipt.read(RECEIPT_MAX_BYTES + 1) if receipt else b''
    if not data or receipt.mimetype not in RECEIPT_TYPES or len(data) > RECEIPT_MAX_BYTES:
        flash('أرفق صورة الحوالة (صورة أو PDF، حتى 4 ميغابايت).', 'error')
        return redirect(url_for('flex_agents.agent_portal'))
    note = (request.form.get('note') or '').strip()[:500]
    with flex_db() as c:
        business_id, laundry_name, laundry_phone = None, None, None
        if kind == 'renew':
            try:
                business_id = int(request.form.get('business_id', '0'))
            except ValueError:
                business_id = 0
            if not c.execute("SELECT 1 FROM businesses WHERE id=? AND agent_id=?",
                             (business_id, agent['id'])).fetchone():
                flash('اختر مغسلة من مغاسلك.', 'error')
                return redirect(url_for('flex_agents.agent_portal'))
        else:
            laundry_name = (request.form.get('laundry_name') or '').strip()[:120]
            laundry_phone = normalize_phone(request.form.get('laundry_phone'))
            if not laundry_name or len(laundry_phone) < 8:
                flash('اكتب اسم المغسلة ورقم الهاتف الذي سجّلت به في FLEX.', 'error')
                return redirect(url_for('flex_agents.agent_portal'))
        c.execute(
            """INSERT INTO agent_requests(agent_id,kind,business_id,laundry_name,laundry_phone,months,amount,note,receipt,receipt_type)
               VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (agent['id'], kind, business_id, laundry_name, laundry_phone, months,
             request_amount(kind, months), note, data, receipt.mimetype))
    flash('وصل الطلب. التفعيل يتم من RT Studio بعد التأكد من الحوالة.', 'success')
    return redirect(url_for('flex_agents.agent_portal'))


@agents_bp.post('/agents/password')
@agent_required
def agent_change_password(agent):
    check_agent_csrf()
    current = request.form.get('current', '')
    new = request.form.get('new', '')
    if not check_password_hash(agent['password_hash'], current):
        flash('كلمة المرور الحالية غير صحيحة.', 'error')
    elif len(new) < 8 or new != request.form.get('confirm', ''):
        flash('كلمة المرور الجديدة 8 أحرف على الأقل، ويجب أن تتطابق.', 'error')
    else:
        new_hash = generate_password_hash(new)
        with flex_db() as c:
            c.execute("UPDATE agents SET password_hash=? WHERE id=?", (new_hash, agent['id']))
        session['agent_pw'] = _fingerprint(new_hash)
        flash('تم تغيير كلمة المرور.', 'success')
    return redirect(url_for('flex_agents.agent_portal'))


# ---------------- Superadmin side ----------------

def superadmin_context():
    with flex_db() as c:
        agents = [dict(r) for r in c.execute(
            """SELECT a.*,
                 (SELECT COUNT(*) FROM businesses b WHERE b.agent_id=a.id) laundries,
                 (SELECT COALESCE(SUM(commission),0) FROM agent_commissions m WHERE m.agent_id=a.id AND m.settled=0) due,
                 (SELECT COALESCE(SUM(commission),0) FROM agent_commissions m WHERE m.agent_id=a.id AND m.settled=1) settled
               FROM agents a ORDER BY a.created_at DESC""").fetchall()]
        pending = [dict(r) for r in c.execute(
            """SELECT r.id,r.kind,r.months,r.amount,r.note,r.laundry_name,r.laundry_phone,r.created_at,
                      a.full_name agent_name,a.country,b.name business_name
               FROM agent_requests r JOIN agents a ON a.id=r.agent_id
               LEFT JOIN businesses b ON b.id=r.business_id
               WHERE r.status='pending' ORDER BY r.id""").fetchall()]
    for p in pending:
        p['commission'] = request_commission(p['kind'], p['months'])
    return {'flex_agents': agents, 'agent_requests': pending, 'agent_countries': COUNTRIES}


def _admin_only():
    if not session.get('is_superadmin'):
        abort(403)


@agents_bp.post('/superadmin/agents')
def admin_create_agent():
    _admin_only()
    full_name = (request.form.get('full_name') or '').strip()[:120]
    phone = normalize_phone(request.form.get('phone'))
    country = request.form.get('country')
    id_number = (request.form.get('id_number') or '').strip()[:40]
    if not full_name or len(phone) < 8 or country not in COUNTRIES:
        flash('أكمل بيانات الوكيل: الاسم والهاتف الدولي والدولة.', 'error')
        return redirect(url_for('super_admin') + '#flex-agents')
    temporary = secrets.token_urlsafe(6)
    with flex_db() as c:
        if c.execute("SELECT 1 FROM agents WHERE phone=?", (phone,)).fetchone():
            flash('هذا الرقم مسجّل لوكيل آخر.', 'error')
            return redirect(url_for('super_admin') + '#flex-agents')
        c.execute("INSERT INTO agents(full_name,phone,country,id_number,password_hash) VALUES(?,?,?,?,?)",
                  (full_name, phone, country, id_number, generate_password_hash(temporary)))
    flash(f"تم إنشاء حساب الوكيل {full_name}. الدخول من rtstudio.store/agents برقم {phone} وكلمة المرور المؤقتة: {temporary}", 'success')
    return redirect(url_for('super_admin') + '#flex-agents')


@agents_bp.post('/superadmin/agents/<int:agent_id>')
def admin_agent_action(agent_id):
    _admin_only()
    action = request.form.get('action')
    with flex_db() as c:
        agent = c.execute("SELECT * FROM agents WHERE id=?", (agent_id,)).fetchone()
        if not agent:
            abort(404)
        if action == 'settle':
            c.execute("UPDATE agent_commissions SET settled=1,settled_at=CURRENT_TIMESTAMP WHERE agent_id=? AND settled=0",
                      (agent_id,))
            flash(f"تم تسجيل تسوية عمولات {agent['full_name']}.", 'success')
        elif action == 'toggle':
            c.execute("UPDATE agents SET active=1-active WHERE id=?", (agent_id,))
            flash('تم تغيير حالة الوكيل.', 'success')
        elif action == 'reset_password':
            temporary = secrets.token_urlsafe(6)
            c.execute("UPDATE agents SET password_hash=? WHERE id=?", (generate_password_hash(temporary), agent_id))
            flash(f"كلمة المرور المؤقتة للوكيل {agent['full_name']}: {temporary}", 'success')
        elif action == 'link':
            try:
                business_id = int(request.form.get('business_id', '0'))
            except ValueError:
                business_id = 0
            c.execute("UPDATE businesses SET agent_id=? WHERE id=?", (agent_id, business_id))
            flash('تم ربط المغسلة بالوكيل.', 'success')
    return redirect(url_for('super_admin') + '#flex-agents')


@agents_bp.get('/superadmin/agent-requests/<int:request_id>/receipt')
def admin_receipt(request_id):
    _admin_only()
    with flex_db() as c:
        row = c.execute("SELECT receipt,receipt_type FROM agent_requests WHERE id=?", (request_id,)).fetchone()
    if not row or not row['receipt']:
        abort(404)
    return Response(row['receipt'], mimetype=row['receipt_type'],
                    headers={'Content-Disposition': 'inline', 'Cache-Control': 'private, no-store'})


@agents_bp.post('/superadmin/agent-requests/<int:request_id>')
def admin_decide_request(request_id):
    _admin_only()
    action = request.form.get('action')
    with flex_db() as c:
        req = c.execute("SELECT * FROM agent_requests WHERE id=? AND status='pending'", (request_id,)).fetchone()
        if not req:
            flash('الطلب غير موجود أو تمت معالجته.', 'error')
            return redirect(url_for('super_admin') + '#flex-agents')
        if action == 'reject':
            c.execute("UPDATE agent_requests SET status='rejected',admin_note=?,decided_at=CURRENT_TIMESTAMP WHERE id=?",
                      ((request.form.get('admin_note') or '').strip()[:300], request_id))
            flash('تم رفض الطلب.', 'success')
            return redirect(url_for('super_admin') + '#flex-agents')

        business_id = req['business_id']
        if req['kind'] == 'new':
            phone = '+' + req['laundry_phone']
            business = c.execute(
                "SELECT b.id FROM businesses b JOIN users u ON u.business_id=b.id WHERE u.phone=? LIMIT 1",
                (phone,)).fetchone()
            if not business:
                flash('لم أجد حساب FLEX بهذا الرقم. اطلب من المغسلة التسجيل أولاً من rtstudio.store/flex/register.', 'error')
                return redirect(url_for('super_admin') + '#flex-agents')
            business_id = business['id']

        account = c.execute("SELECT subscription_end FROM businesses WHERE id=?", (business_id,)).fetchone()
        base = datetime.now()
        if account and account['subscription_end']:
            try:
                end = datetime.fromisoformat(account['subscription_end'])
                if end > base:
                    base = end
            except ValueError:
                pass
        new_end = base + timedelta(days=req['months'] * 30)
        c.execute("UPDATE businesses SET subscription_status='active',subscription_end=?,setup_paid=1,agent_id=? WHERE id=?",
                  (new_end.isoformat(timespec='minutes'), req['agent_id'], business_id))
        c.execute("UPDATE agent_requests SET status='approved',business_id=?,decided_at=CURRENT_TIMESTAMP WHERE id=?",
                  (business_id, request_id))
        label = ('اشتراك جديد + تأسيس' if req['kind'] == 'new' else 'تجديد') + f" · {req['months']} أشهر"
        c.execute("""INSERT INTO agent_commissions(agent_id,request_id,business_id,description,paid_amount,commission)
                     VALUES(?,?,?,?,?,?)""",
                  (req['agent_id'], request_id, business_id, label, req['amount'],
                   request_commission(req['kind'], req['months'])))
    flash(f"تم التفعيل حتى {new_end:%d/%m/%Y} وتسجيل عمولة الوكيل.", 'success')
    return redirect(url_for('super_admin') + '#flex-agents')
