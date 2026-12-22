"""What RT Studio has collected for FLEX, in US dollars. Superadmin only.

flex_payments holds what laundries paid RT Studio directly: the one-time setup fee and every subscription.
Rows keep the laundry's name, so the accounts stay right after an account is deleted.
What comes through an agent stays in agent_commissions; here RT Studio's arrived share is added to the totals.
"""
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, abort, flash, redirect, request, session, url_for

from flex_agents import PLANS, SETUP_PRICE, flex_db

billing_bp = Blueprint('flex_billing', __name__)
METHODS = ['نقدي', 'تحويل بنكي', 'محفظة إلكترونية', 'أخرى']
DUE_SOON_DAYS = 14


def today():
    return datetime.now(timezone(timedelta(hours=2))).date()


def plan_name(months):
    return 'سنة' if months == 12 else f'{months} أشهر'


@billing_bp.app_template_filter('usd')
def usd(value):
    """61 -> 61, 29.9 -> 29.90"""
    return f"{value:,.2f}".removesuffix('.00')


@billing_bp.record_once
def _init(state):
    with flex_db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS flex_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            business_id INTEGER,
            business_name TEXT NOT NULL,
            kind TEXT NOT NULL,
            months INTEGER,
            amount REAL NOT NULL,
            method TEXT NOT NULL DEFAULT 'نقدي',
            paid_on TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)


def record(connection, account, kind, amount, months=None, method=None, paid_on=None, note=''):
    connection.execute(
        "INSERT INTO flex_payments(business_id,business_name,kind,months,amount,method,paid_on,note) VALUES(?,?,?,?,?,?,?,?)",
        (account['id'], account['name'], kind, months, round(amount, 2), method if method in METHODS else METHODS[0],
         (paid_on or today()).isoformat(), note))


def setup_fee_paid(connection, business_id):
    return bool(connection.execute(
        """SELECT 1 FROM flex_payments WHERE business_id=? AND kind='setup'
           UNION SELECT 1 FROM agent_commissions WHERE business_id=? AND description LIKE 'مغسلة جديدة%'""",
        (business_id, business_id)).fetchone())


def amount_field(name, default):
    """A typed amount, the default when left empty, or None when it is not a sensible number."""
    raw = (request.form.get(name) or '').strip().replace(',', '.')
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if 0 < value <= 100000 else None


def superadmin_context():
    if not session.get('is_superadmin'):
        return {}
    now = today()
    with flex_db() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT id,business_id,business_name,kind,months,amount,method,paid_on,COALESCE(note,'') note,NULL agent FROM flex_payments
               UNION ALL
               SELECT NULL,m.business_id,COALESCE(b.name,m.description),'agent',NULL,ROUND(m.paid_amount-m.commission,2),'عن طريق الوكيل',
                      substr(COALESCE(m.settled_at,m.created_at),1,10),m.description,a.full_name
               FROM agent_commissions m LEFT JOIN businesses b ON b.id=m.business_id LEFT JOIN agents a ON a.id=m.agent_id
               WHERE m.settled=1
               ORDER BY paid_on DESC,id DESC""")]
        accounts = [dict(r) for r in c.execute(
            "SELECT id,name,subscription_status,subscription_end,setup_paid,trial_started_at FROM businesses ORDER BY name")]
        setup_done = {a['id'] for a in accounts if setup_fee_paid(c, a['id'])}
    paid_by, months = {}, {}
    for r in rows:
        r['what'] = {'setup': 'رسوم التأسيس', 'agent': f"حصتك من الوكيل {r['agent'] or ''}".strip()}.get(r['kind']) or f"اشتراك {plan_name(r['months'])}"
        paid_by[r['business_id']] = round(paid_by.get(r['business_id'], 0) + r['amount'], 2)
        month = months.setdefault(r['paid_on'][:7], {'label': f"{r['paid_on'][5:7]}/{r['paid_on'][:4]}", 'total': 0, 'count': 0})
        month['total'] = round(month['total'] + r['amount'], 2)
        month['count'] += 1
    total = lambda kind=None: round(sum(r['amount'] for r in rows if kind in (None, r['kind'])), 2)
    due = []
    for a in accounts:
        if a['subscription_status'] not in ('active', 'expired') or not a['subscription_end']:
            continue
        try:
            end = date.fromisoformat(a['subscription_end'][:10])
        except ValueError:
            continue
        a['days'] = (end - now).days
        if a['days'] <= DUE_SOON_DAYS:
            a['trial'] = bool(a['trial_started_at'] and not a['setup_paid'])
            a['owes_setup'] = a['id'] not in setup_done
            due.append(a)
    return {'billing_rows': rows, 'billing_months': list(months.values()), 'billing_paid_by': paid_by, 'billing_setup_done': setup_done,
            'billing_due': sorted(due, key=lambda a: a['days']), 'billing_accounts': accounts, 'billing_methods': METHODS,
            'billing_plans': PLANS, 'billing_setup_price': SETUP_PRICE, 'billing_today': now.isoformat(),
            'billing_totals': {'all': total(), 'month': months.get(now.isoformat()[:7], {}).get('total', 0),
                               'setup': total('setup'), 'sub': total('sub'), 'agent': total('agent')}}


def _back():
    return redirect(url_for('super_admin') + '#flex-billing')


@billing_bp.post('/superadmin/flex/payments')
def add_payment():
    if not session.get('is_superadmin'):
        abort(403)
    what = request.form.get('what') or ''
    months = int(what) if what.isdigit() and int(what) in PLANS else None
    if what != 'setup' and months is None:
        flash('اختر الدفعة: رسوم التأسيس أو مدة الاشتراك.', 'error')
        return _back()
    amount = amount_field('amount', SETUP_PRICE if what == 'setup' else PLANS[months])
    try:
        paid_on = date.fromisoformat(request.form.get('paid_on') or today().isoformat())
    except ValueError:
        paid_on = None
    if amount is None or paid_on is None or paid_on > today():
        flash('تحقق من المبلغ والتاريخ.', 'error')
        return _back()
    with flex_db() as c:
        c.execute('BEGIN IMMEDIATE')
        account = c.execute('SELECT id,name FROM businesses WHERE id=?', (request.form.get('business_id', type=int),)).fetchone()
        if not account:
            flash('اختر المغسلة.', 'error')
            return _back()
        if what == 'setup' and setup_fee_paid(c, account['id']):
            flash(f"رسوم التأسيس لمغسلة {account['name']} مسجّلة من قبل.", 'error')
            return _back()
        record(c, account, 'setup' if what == 'setup' else 'sub', amount, months, request.form.get('method'), paid_on,
               (request.form.get('note') or '').strip()[:200])
    flash(f"تم تسجيل {usd(amount)}$ من {account['name']}. مدة الاشتراك لم تتغير.", 'success')
    return _back()


@billing_bp.post('/superadmin/flex/payments/<int:payment_id>/delete')
def delete_payment(payment_id):
    if not session.get('is_superadmin'):
        abort(403)
    with flex_db() as c:
        gone = c.execute('DELETE FROM flex_payments WHERE id=?', (payment_id,)).rowcount
    flash('تم حذف الدفعة من الحسابات.' if gone else 'الدفعة غير موجودة.', 'success' if gone else 'error')
    return _back()
