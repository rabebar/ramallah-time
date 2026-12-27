"""FLEX agents (وكلاء FLEX) — superadmin only.

Agents have no login and no page on the site. RT Studio keeps the agent
register here, records payments the agent reports on WhatsApp (which is what
activates or renews a laundry), tracks commissions, and opens ready WhatsApp
messages to the agent.

Commission: 20$ flat on the setup fee of a new laundry, plus 35% of every
subscription or renewal of a laundry linked to the agent.
"""
import urllib.parse
from datetime import datetime, timedelta

from flask import Blueprint, abort, flash, redirect, request, session, url_for

agents_bp = Blueprint('flex_agents', __name__)

from flex_dryclean.pricing import PRICES

SETUP_PRICE = PRICES['USD']['setup']  # agents' accounts are kept in dollars
SETUP_COMMISSION = 20.0
COMMISSION_RATE = 0.35
PLANS = {months: PRICES['USD'][months] for months in (3, 6, 12)}
COUNTRIES = ['فلسطين', 'الأردن', 'سوريا', 'الكويت']
RENEW_SOON_DAYS = 14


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
            note TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS agent_commissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id INTEGER NOT NULL,
            business_id INTEGER,
            description TEXT NOT NULL,
            paid_amount REAL NOT NULL,
            commission REAL NOT NULL,
            agent_kept INTEGER NOT NULL DEFAULT 1,
            settled INTEGER NOT NULL DEFAULT 0,
            settled_at TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        mcols = {r['name'] for r in c.execute("PRAGMA table_info(agent_commissions)").fetchall()}
        if 'agent_kept' not in mcols:
            c.execute("ALTER TABLE agent_commissions ADD COLUMN agent_kept INTEGER NOT NULL DEFAULT 1")
        cols = {r['name'] for r in c.execute("PRAGMA table_info(businesses)").fetchall()}
        if 'agent_id' not in cols:
            c.execute("ALTER TABLE businesses ADD COLUMN agent_id INTEGER")


@agents_bp.record_once
def _init(state):
    ensure_tables()


def payment_amount(kind, months):
    return round(PLANS[months] + (SETUP_PRICE if kind == 'new' else 0), 2)


def payment_commission(kind, months):
    return round(PLANS[months] * COMMISSION_RATE + (SETUP_COMMISSION if kind == 'new' else 0), 2)


def normalize_phone(raw):
    digits = ''.join(ch for ch in (raw or '') if ch.isdigit())
    if digits.startswith('00'):
        digits = digits[2:]
    return digits


def wa_link(phone, text):
    return f"https://wa.me/{phone}?text={urllib.parse.quote(text)}"


def _dmy(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else ''


def superadmin_context():
    if not session.get('is_superadmin'):
        return {}
    now = datetime.now()
    with flex_db() as c:
        agents = [dict(r) for r in c.execute(
            """SELECT a.*,
                 (SELECT COALESCE(SUM(paid_amount),0) FROM agent_commissions m WHERE m.agent_id=a.id) total_paid,
                 (SELECT COALESCE(SUM(commission),0) FROM agent_commissions m WHERE m.agent_id=a.id) total_agent,
                 (SELECT COALESCE(SUM(paid_amount-commission),0) FROM agent_commissions m WHERE m.agent_id=a.id AND m.settled=0) owed
               FROM agents a ORDER BY a.active DESC, a.created_at DESC""").fetchall()]
        payments = [dict(r) for r in c.execute(
            """SELECT m.*, b.name laundry FROM agent_commissions m LEFT JOIN businesses b ON b.id=m.business_id
               ORDER BY m.id DESC""").fetchall()]
        laundries = [dict(r) for r in c.execute(
            "SELECT id,name,agent_id,subscription_status,subscription_end FROM businesses ORDER BY name").fetchall()]
    renew_soon_total = 0
    for a in agents:
        a['total_mine'] = round(a['total_paid'] - a['total_agent'], 2)
        a['payments'] = [p for p in payments if p['agent_id'] == a['id']][:30]
        for p in a['payments']:
            p['mine'] = round(p['paid_amount'] - p['commission'], 2)
        a['laundries'] = []
        for l in laundries:
            if l['agent_id'] != a['id']:
                continue
            l = dict(l)
            l['days_left'] = None
            if l['subscription_end']:
                try:
                    l['days_left'] = (datetime.fromisoformat(l['subscription_end']) - now).days
                except ValueError:
                    pass
            l['renew_soon'] = l['subscription_status'] != 'active' or (
                l['days_left'] is not None and l['days_left'] <= RENEW_SOON_DAYS)
            if l['renew_soon']:
                renew_soon_total += 1
                if l['subscription_status'] == 'active':
                    when = f"ينتهي بتاريخ {_dmy(l['subscription_end'])}"
                else:
                    when = "منتهي حالياً"
                l['wa_renew'] = wa_link(a['phone'],
                    f"مرحباً {a['full_name']}، اشتراك مغسلة «{l['name']}» في FLEX {when}. "
                    f"يرجى التواصل معهم للتجديد وإرسال صورة الحوالة لنا. شكراً — RT Studio")
            a['laundries'].append(l)
        a['wa_hello'] = wa_link(a['phone'], f"مرحباً {a['full_name']}، معك RT Studio بخصوص وكالة FLEX.")
        a['wa_statement'] = wa_link(a['phone'],
            f"مرحباً {a['full_name']}، كشف حسابك في FLEX: مجموع ما دفعته المغاسل عن طريقك {a['total_paid']:.2f}$، "
            f"عمولتك منها {a['total_agent']:.2f}$ (20$ من كل تأسيس + 35% من كل اشتراك وتجديد)، "
            f"وحصة RT Studio {a['total_mine']:.2f}$. " + (f"المتبقي عليك تحويله لنا: {a['owed']:.2f}$. " if a['owed'] else "لا يوجد مبالغ متبقية عليك. ") +
            f"عدد المغاسل المسجلة عن طريقك: {len(a['laundries'])}. — RT Studio")
    totals = {
        'paid': round(sum(a['total_paid'] for a in agents), 2),
        'agent': round(sum(a['total_agent'] for a in agents), 2),
        'mine': round(sum(a['total_mine'] for a in agents), 2),
        'owed': round(sum(a['owed'] for a in agents), 2),
    }
    return {'flex_agents': agents, 'agents_totals': totals, 'agent_countries': COUNTRIES, 'agent_plans': PLANS,
            'agent_laundry_choices': laundries, 'agents_renew_soon': renew_soon_total}


def _admin_only():
    if not session.get('is_superadmin'):
        abort(403)


def _back():
    return redirect(url_for('super_admin') + '#flex-agents')


@agents_bp.post('/superadmin/agents')
def admin_create_agent():
    _admin_only()
    full_name = (request.form.get('full_name') or '').strip()[:120]
    phone = normalize_phone(request.form.get('phone'))
    country = request.form.get('country')
    id_number = (request.form.get('id_number') or '').strip()[:40]
    note = (request.form.get('note') or '').strip()[:300]
    if not full_name or len(phone) < 9 or country not in COUNTRIES:
        flash('أكمل بيانات الوكيل: الاسم، والهاتف مع مفتاح الدولة، والدولة.', 'error')
        return _back()
    with flex_db() as c:
        if c.execute("SELECT 1 FROM agents WHERE phone=?", (phone,)).fetchone():
            flash('هذا الرقم مسجّل لوكيل آخر.', 'error')
            return _back()
        c.execute("INSERT INTO agents(full_name,phone,country,id_number,note) VALUES(?,?,?,?,?)",
                  (full_name, phone, country, id_number, note))
    flash(f"تمت إضافة الوكيل {full_name}.", 'success')
    return _back()


@agents_bp.post('/superadmin/agents/<int:agent_id>')
def admin_agent_action(agent_id):
    _admin_only()
    action = request.form.get('action')
    with flex_db() as c:
        agent = c.execute("SELECT * FROM agents WHERE id=?", (agent_id,)).fetchone()
        if not agent:
            abort(404)
        if action == 'received':
            try:
                payment_id = int(request.form.get('payment_id', '0'))
            except ValueError:
                payment_id = 0
            c.execute("UPDATE agent_commissions SET settled=1,settled_at=CURRENT_TIMESTAMP WHERE id=? AND agent_id=?",
                      (payment_id, agent_id))
            flash('تم تسجيل وصول حصتك من هذه الدفعة.', 'success')
        elif action == 'toggle':
            c.execute("UPDATE agents SET active=1-active WHERE id=?", (agent_id,))
            flash('تم تغيير حالة الوكيل.', 'success')
        elif action == 'payment':
            kind = request.form.get('kind')
            try:
                months = int(request.form.get('months', '0'))
                business_id = int(request.form.get('business_id', '0'))
            except ValueError:
                months, business_id = 0, 0
            account = c.execute("SELECT id,name,subscription_end FROM businesses WHERE id=?", (business_id,)).fetchone()
            if kind not in ('new', 'renew') or months not in PLANS or not account:
                flash('اختر المغسلة ونوع الدفعة والباقة.', 'error')
                return _back()
            base = datetime.now()
            if account['subscription_end']:
                try:
                    end = datetime.fromisoformat(account['subscription_end'])
                    if end > base:
                        base = end
                except ValueError:
                    pass
            new_end = base + timedelta(days=months * 30)
            c.execute("UPDATE businesses SET subscription_status='active',subscription_end=?,setup_paid=1,agent_id=? WHERE id=?",
                      (new_end.isoformat(timespec='minutes'), agent_id, business_id))
            label = ('مغسلة جديدة: تأسيس + ' if kind == 'new' else 'تجديد: ') + \
                    f"{months} أشهر · {account['name']}"
            commission = payment_commission(kind, months)
            amount = payment_amount(kind, months)
            # The agent always collects from the laundry, keeps his commission and transfers
            # RT Studio its share. 'settled' = RT Studio's share has arrived. Activation may
            # happen on a transfer-receipt photo before the money lands ('pending').
            arrived = 0 if request.form.get('received') == 'pending' else 1
            c.execute("""INSERT INTO agent_commissions(agent_id,business_id,description,paid_amount,commission,agent_kept,settled,settled_at)
                         VALUES(?,?,?,?,?,1,?,CASE WHEN ?=1 THEN CURRENT_TIMESTAMP END)""",
                      (agent_id, business_id, label, amount, commission, arrived, arrived))
            mine = round(amount - commission, 2)
            if arrived:
                note = f"حصتك {mine:.2f}$ وصلت، والوكيل خصم عمولته {commission:.2f}$."
            else:
                note = f"حصتك {mine:.2f}$ بانتظار وصول الحوالة — اكبس «وصل المبلغ» لما توصل."
            flash(f"تم تفعيل «{account['name']}» حتى {new_end:%d/%m/%Y}. {note}", 'success')
        elif action == 'unlink':
            try:
                business_id = int(request.form.get('business_id', '0'))
            except ValueError:
                business_id = 0
            c.execute("UPDATE businesses SET agent_id=NULL WHERE id=? AND agent_id=?", (business_id, agent_id))
            flash('تم فك ربط المغسلة عن الوكيل.', 'success')
    return _back()
