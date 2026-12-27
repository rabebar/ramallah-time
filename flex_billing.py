"""What RT Studio has collected for FLEX. Superadmin only.

Laundries in Palestine pay in shekels and the rest in US dollars; the two are shown side by side, never added together.

flex_payments holds what laundries paid RT Studio directly: the one-time setup fee and every subscription.
Rows keep the laundry's name, so the accounts stay right after an account is deleted.
What comes through an agent stays in agent_commissions; here RT Studio's arrived share is added to the totals.
"""
import io
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, Response, abort, flash, redirect, request, session, url_for

from flex_agents import PLANS, flex_db
from flex_dryclean import pricing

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
        c.executescript(pricing.TABLES)
        if 'currency' not in {r['name'] for r in c.execute('PRAGMA table_info(flex_payments)')}:
            c.execute("ALTER TABLE flex_payments ADD COLUMN currency TEXT NOT NULL DEFAULT 'USD'")


def record(connection, account, kind, amount, months=None, method=None, paid_on=None, note='', currency='USD'):
    connection.execute(
        "INSERT INTO flex_payments(business_id,business_name,kind,months,amount,method,paid_on,note,currency) VALUES(?,?,?,?,?,?,?,?,?)",
        (account['id'], account['name'], kind, months, round(amount, 2), method if method in METHODS else METHODS[0],
         (paid_on or today()).isoformat(), note, currency))


setup_fee_paid = pricing.setup_recorded


def account_prices(account):
    """Adds to an account row what it pays: its currency, and each price as text."""
    currency = pricing.pay_currency(account.get('currency'), account.get('login_phone'))
    account['pay_currency'] = currency
    account['pay_text'] = {key: pricing.show(value, currency) for key, value in pricing.PRICES[currency].items()}
    return account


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
            """SELECT id,business_id,business_name,kind,months,amount,currency,method,paid_on,COALESCE(note,'') note,NULL agent FROM flex_payments
               UNION ALL
               SELECT NULL,m.business_id,COALESCE(b.name,m.description),'agent',NULL,ROUND(m.paid_amount-m.commission,2),'USD','عن طريق الوكيل',
                      substr(COALESCE(m.settled_at,m.created_at),1,10),m.description,a.full_name
               FROM agent_commissions m LEFT JOIN businesses b ON b.id=m.business_id LEFT JOIN agents a ON a.id=m.agent_id
               WHERE m.settled=1
               ORDER BY paid_on DESC,id DESC""")]
        accounts = [dict(r) for r in c.execute(
            "SELECT id,name,subscription_status,subscription_end,setup_paid,trial_started_at FROM businesses ORDER BY name")]
        setup_done = {a['id'] for a in accounts if setup_fee_paid(c, a['id'])}
        claims = [dict(r) for r in c.execute(
            """SELECT x.*,b.name,b.subscription_status,(SELECT u.phone FROM users u WHERE u.business_id=b.id AND u.role='owner' ORDER BY u.id LIMIT 1) phone
               FROM flex_claims x JOIN businesses b ON b.id=x.business_id WHERE x.status='waiting' ORDER BY x.id""")]
        details = c.execute('SELECT holder,phone,iban,qr IS NOT NULL has_qr,updated_at FROM rt_payment_details WHERE id=1').fetchone()
    for claim in claims:
        claim['what'] = f"اشتراك {pricing.plan_name(claim['months'])}" + (' + رسوم التأسيس' if claim['setup'] else '')
        claim['text'] = pricing.show(claim['amount'], claim['currency'])
        claim['code'] = pricing.transfer_code(claim['business_id'])
    paid_by, months = {}, {}

    def add(totals, r):
        totals[r['currency']] = round(totals.get(r['currency'], 0) + r['amount'], 2)
    for r in rows:
        r['what'] = {'setup': 'رسوم التأسيس', 'agent': f"حصتك من الوكيل {r['agent'] or ''}".strip()}.get(r['kind']) or f"اشتراك {plan_name(r['months'])}"
        r['text'] = pricing.show(r['amount'], r['currency'])
        add(paid_by.setdefault(r['business_id'], {}), r)
        month = months.setdefault(r['paid_on'][:7], {'label': f"{r['paid_on'][5:7]}/{r['paid_on'][:4]}", 'sums': {}, 'count': 0})
        add(month['sums'], r)
        month['count'] += 1
    for month in months.values():
        month['total'] = pricing.mix(month['sums'])

    def total(kind=None):
        sums = {}
        for r in rows:
            if kind in (None, r['kind']):
                add(sums, r)
        return pricing.mix(sums)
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
    return {'billing_rows': rows, 'billing_months': list(months.values()), 'billing_paid_by': {key: pricing.mix(sums) for key, sums in paid_by.items()}, 'billing_setup_done': setup_done,
            'billing_due': sorted(due, key=lambda a: a['days']), 'billing_accounts': accounts, 'billing_methods': METHODS,
            'billing_plans': PLANS, 'billing_today': now.isoformat(), 'billing_prices': pricing.PRICES, 'billing_show': pricing.show,
            'billing_claims': claims, 'billing_details': dict(details) if details else {}, 'billing_iban': pricing.spaced(details['iban']) if details else '',
            'billing_confirmed': session.pop('flex_confirmed', None),
            'billing_totals': {'all': total(), 'month': months.get(now.isoformat()[:7], {}).get('total', '0'),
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
    try:
        paid_on = date.fromisoformat(request.form.get('paid_on') or today().isoformat())
    except ValueError:
        paid_on = None
    with flex_db() as c:
        c.execute('BEGIN IMMEDIATE')
        account = c.execute('SELECT id,name FROM businesses WHERE id=?', (request.form.get('business_id', type=int),)).fetchone()
        if not account:
            flash('اختر المغسلة.', 'error')
            return _back()
        currency = request.form.get('currency')
        if currency not in pricing.PRICES:
            currency = pricing.quote(c, account['id'])['currency']
        amount = amount_field('amount', pricing.PRICES[currency]['setup' if what == 'setup' else months])
        if amount is None or paid_on is None or paid_on > today():
            flash('تحقق من المبلغ والتاريخ.', 'error')
            return _back()
        if what == 'setup' and setup_fee_paid(c, account['id']):
            flash(f"رسوم التأسيس لمغسلة {account['name']} مسجّلة من قبل.", 'error')
            return _back()
        record(c, account, 'setup' if what == 'setup' else 'sub', amount, months, request.form.get('method'), paid_on,
               (request.form.get('note') or '').strip()[:200], currency)
    flash(f"تم تسجيل {pricing.show(amount, currency)} من {account['name']}. مدة الاشتراك لم تتغير.", 'success')
    return _back()


@billing_bp.post('/superadmin/flex/payments/<int:payment_id>/delete')
def delete_payment(payment_id):
    if not session.get('is_superadmin'):
        abort(403)
    with flex_db() as c:
        gone = c.execute('DELETE FROM flex_payments WHERE id=?', (payment_id,)).rowcount
    flash('تم حذف الدفعة من الحسابات.' if gone else 'الدفعة غير موجودة.', 'success' if gone else 'error')
    return _back()


@billing_bp.post('/superadmin/flex/claims/<int:claim_id>/<any(confirm,reject):decision>')
def decide_claim(claim_id, decision):
    """The laundry said it sent the money. Confirm only after seeing it in the bank account: this turns the laundry on."""
    if not session.get('is_superadmin'):
        abort(403)
    with flex_db() as c:
        c.execute('BEGIN IMMEDIATE')
        claim = c.execute(
            """SELECT x.*,b.name,(SELECT u.phone FROM users u WHERE u.business_id=b.id AND u.role='owner' ORDER BY u.id LIMIT 1) phone
               FROM flex_claims x JOIN businesses b ON b.id=x.business_id WHERE x.id=? AND x.status='waiting'""", (claim_id,)).fetchone()
        if not claim:
            flash('هذه الدفعة تقررت من قبل.', 'error')
            return _back()
        c.execute('UPDATE flex_claims SET status=?,decided_at=CURRENT_TIMESTAMP WHERE id=?', ('confirmed' if decision == 'confirm' else 'rejected', claim_id))
        first = claim['name']
        if decision == 'reject':
            text = (f"مرحبا، بخصوص اشتراك «{first}» على FLEX: لسه ما وصلنا تحويل {pricing.show(claim['amount'], claim['currency'], word=True)}. "
                    'لو سمحت شيّك على تطبيق البنك إذا التحويل تم، وابعتلنا التفاصيل.')
            flash(f'تم تسجيل أن مبلغ {first} لم يصل. الاشتراك لم يتغير.', 'success')
        else:
            account = {'id': claim['business_id'], 'name': claim['name']}
            setup = pricing.PRICES[claim['currency']]['setup'] if claim['setup'] and not setup_fee_paid(c, account['id']) else 0
            end = pricing.extend(c, account['id'], claim['months'])
            record(c, account, 'sub', claim['amount'] - setup, claim['months'], METHODS[1], currency=claim['currency'])
            if setup:
                record(c, account, 'setup', setup, method=METHODS[1], currency=claim['currency'])
            until = f'{end[8:10]}/{end[5:7]}/{end[:4]}'
            text = (f"مرحبا، وصلنا المبلغ {pricing.show(claim['amount'], claim['currency'], word=True)}، واشتراك «{first}» على FLEX صار فعّال لحد {until}. "
                    'شكرا إلكم، وإذا احتجتم أي إشي إحنا موجودين.')
            flash(f"تم تفعيل {first} لحد {until}، وتسجّل {pricing.show(claim['amount'], claim['currency'])} في الحسابات.", 'success')
    session['flex_confirmed'] = {'name': first, 'phone': (claim['phone'] or '').lstrip('+'), 'text': text, 'ok': decision == 'confirm'}
    return _back()


def clean_qr(raw):
    """Re-draws the uploaded picture as a plain PNG; anything that is not a picture is refused."""
    from PIL import Image, ImageOps
    try:
        image = Image.open(io.BytesIO(raw))
        if image.width * image.height > 40_000_000:
            return None
        image = ImageOps.exif_transpose(image).convert('RGBA')
    except Exception:
        return None
    page = Image.new('RGBA', image.size, 'white')
    page.alpha_composite(image)
    page = page.convert('RGB')
    page.thumbnail((900, 900))
    out = io.BytesIO()
    page.save(out, 'PNG', optimize=True)
    return out.getvalue()


@billing_bp.post('/superadmin/flex/payment-details')
def save_payment_details():
    if not session.get('is_superadmin'):
        abort(403)
    holder = ' '.join((request.form.get('holder') or '').split())[:120]
    phone = ''.join(ch for ch in request.form.get('phone') or '' if ch.isdigit())
    raw_iban = (request.form.get('iban') or '').strip()
    iban = pricing.clean_iban(raw_iban) if raw_iban else ''
    if not holder or not (phone or raw_iban):
        flash('اكتب اسم صاحب الحساب، ومعه رقم الجوال أو الآيبان.', 'error')
        return _back()
    if iban is None:
        flash('رقم الآيبان غير صحيح. انسخه من تطبيق البنك، ويبدأ بحرفي PS وطوله 29 خانة.', 'error')
        return _back()
    if phone and not 9 <= len(phone) <= 14:
        flash('رقم الجوال غير صحيح.', 'error')
        return _back()
    upload = request.files.get('qr')
    raw = upload.read(8_000_001) if upload and upload.filename else b''
    qr = clean_qr(raw) if raw and len(raw) <= 8_000_000 else None
    if raw and not qr:
        flash('صورة رمز QR غير صالحة. ارفع صورة PNG أو JPG حتى 8 ميغا.', 'error')
        return _back()
    with flex_db() as c:
        c.execute("INSERT OR IGNORE INTO rt_payment_details(id) VALUES(1)")
        c.execute('UPDATE rt_payment_details SET holder=?,phone=?,iban=?,updated_at=CURRENT_TIMESTAMP WHERE id=1', (holder, phone, iban))
        if qr or request.form.get('remove_qr'):
            c.execute('UPDATE rt_payment_details SET qr=? WHERE id=1', (qr,))
    flash('تم حفظ بيانات الدفع. راجعها بالمعاينة قبل ما تعتمد عليها.', 'success')
    return _back()


@billing_bp.get('/superadmin/flex/payment-qr.png')
def payment_qr_preview():
    if not session.get('is_superadmin'):
        abort(403)
    with flex_db() as c:
        row = c.execute('SELECT qr FROM rt_payment_details WHERE id=1').fetchone()
    if not row or not row['qr']:
        abort(404)
    return Response(row['qr'], mimetype='image/png', headers={'Cache-Control': 'no-store'})
