"""Contact requests from the public pages.

A form (name, phone, email, message) that the home page offers to everyone. TikTok's own browser does not let a page
open WhatsApp, so there the WhatsApp buttons open the same form. The message waits for the admin in /superadmin#contacts, who answers on WhatsApp.
Messages show in the admin panel only; the stats feed gets a count.
"""
import logging
import re
import threading
import time
from collections import defaultdict

from flask import Blueprint, abort, flash, jsonify, redirect, request, session, url_for

contacts_bp = Blueprint('contacts', __name__)
PAGES = {'home': 'الصفحة الرئيسية', 'links': 'صفحة الروابط', 'flex': 'صفحة FLEX', 'debtflex': 'صفحة DebtFlex', 'lajnaflex': 'صفحة لجنة فليكس', 'websites': 'صفحة تصميم المواقع'}
PER_HOUR, MOST_WAITING = 5, 500  # requests from one address, and unanswered requests in all
_sent, _lock, _ready = defaultdict(list), threading.Lock(), False


def _connect():
    global _ready
    from database import get_db_connection
    conn = get_db_connection()
    if not _ready:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS contact_requests (
                id SERIAL PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL, page TEXT NOT NULL,
                email TEXT NOT NULL DEFAULT '', message TEXT NOT NULL DEFAULT '', done BOOLEAN NOT NULL DEFAULT FALSE, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        conn.commit()
        _ready = True
    return conn


def clean_phone(raw):
    """Digits with the country code when it is known; '' when it cannot be a phone number."""
    raw = str(raw or '').strip().translate(str.maketrans('٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789'))
    digits = ''.join(ch for ch in raw if ch in '0123456789')
    if digits.startswith('00'):
        digits = digits[2:]
    elif len(digits) == 10 and digits[:2] == '05':
        digits = ('970' if digits[:3] in ('056', '059') else '972') + digits[1:]
    return digits if 9 <= len(digits) <= 15 else ''


def _too_many(address):
    now = time.time()
    with _lock:
        _sent[address] = [t for t in _sent[address] if now - t < 3600]
        if len(_sent[address]) >= PER_HOUR:
            return True
        _sent[address].append(now)
        if len(_sent) > 5000:
            _sent.clear()
    return False


@contacts_bp.post('/contact')
def add_request():
    data = request.get_json(silent=True) or {}
    if request.headers.get('X-RT-Contact') != '1' or request.headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin':
        abort(403)
    name = ' '.join(str(data.get('name') or '').split())[:80]
    phone = clean_phone(data.get('phone'))
    page = data.get('page') if data.get('page') in PAGES else 'links'
    email = str(data.get('email') or '').strip()[:120]
    message = str(data.get('message') or '').strip()[:1500]
    wrong = 'name' if len(name) < 2 else 'phone' if not phone else 'email' if email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email) \
        else 'message' if len(message) < 2 else None
    if wrong:
        return jsonify(error=wrong), 400
    if _too_many(request.headers.get('CF-Connecting-IP') or request.remote_addr or ''):
        return jsonify(error='busy'), 429
    conn = None
    try:
        conn = _connect()
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) n, COUNT(*) FILTER (WHERE phone=%s AND message=%s) same FROM contact_requests WHERE NOT done", (phone, message))
            waiting = cur.fetchone()
            if waiting['same']:
                return jsonify(ok=True)
            if waiting['n'] >= MOST_WAITING:
                return jsonify(error='busy'), 429
            cur.execute("INSERT INTO contact_requests(name,phone,page,email,message) VALUES(%s,%s,%s,%s,%s)", (name, phone, page, email, message))
        conn.commit()
        return jsonify(ok=True)
    except Exception as e:
        logging.error(f"contact request not saved: {e}")
        return jsonify(error='server'), 500
    finally:
        if conn:
            conn.close()


def _rows(query):
    conn = None
    try:
        conn = _connect()
        with conn.cursor() as cur:
            cur.execute(query)
            return [dict(r) for r in cur.fetchall()]
    except Exception as e:
        logging.error(f"contact requests unavailable: {e}")
        return None
    finally:
        if conn:
            conn.close()


def waiting_count():
    rows = _rows("SELECT COUNT(*) n FROM contact_requests WHERE NOT done")
    return int(rows[0]['n']) if rows else None


def superadmin_context():
    if not session.get('is_superadmin'):
        return {}
    rows = _rows("SELECT * FROM contact_requests ORDER BY done, id DESC LIMIT 300") or []
    for r in rows:
        r['page'] = PAGES.get(r['page'], r['page'])
    return {'contact_requests': rows, 'contacts_waiting': sum(not r['done'] for r in rows)}


@contacts_bp.post('/superadmin/contacts/<int:request_id>')
def update_request(request_id):
    if not session.get('is_superadmin'):
        return redirect(url_for('super_admin_login'))
    query = {'done': "UPDATE contact_requests SET done=TRUE WHERE id=%s", 'waiting': "UPDATE contact_requests SET done=FALSE WHERE id=%s",
             'delete': "DELETE FROM contact_requests WHERE id=%s"}.get(request.form.get('action'))
    if not query:
        abort(400)
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(query, (request_id,))
        conn.commit()
    finally:
        conn.close()
    flash('تم الحفظ', 'success')
    return redirect(url_for('super_admin') + '#contacts')
