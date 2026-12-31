# stats_api.py
# صفحة إحصائيات للقراءة فقط عبر رابط سري: /stats/<STATS_TOKEN>
# - لا تعدّل أي شيء ولا تعرض بيانات شخصية (لا أسماء ولا أرقام هواتف ولا طلبات مفردة).
# - تعمل فقط إذا وُضع المتغير STATS_TOKEN في Render، وإلا تعطي 404.
# - لإلغاء الرابط فورًا: غيّر قيمة STATS_TOKEN في Render أو احذفها.

import hmac
import logging
import os
from datetime import datetime, timezone

from flask import Blueprint, abort, jsonify

import contacts
import visits
from database import get_db_connection

stats_bp = Blueprint('stats_api', __name__)


def _token_ok(token):
    expected = os.environ.get('STATS_TOKEN', '').strip()
    if len(expected) < 24:  # بدون رمز طويل كافٍ تبقى الصفحة مغلقة
        return False
    return hmac.compare_digest(token.encode(), expected.encode())


def _num(value):
    try:
        return float(value) if value is not None and '.' in str(value) else int(value or 0)
    except (TypeError, ValueError):
        return 0


def _kids_numbers():
    data = {'orders': {}, 'items': [], 'app_events': {}}
    conn = None
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT COUNT(*) FILTER (WHERE status = 'pending') AS pending,
                   COUNT(*) FILTER (WHERE status = 'paid') AS paid,
                   COALESCE(SUM(amount) FILTER (WHERE status = 'paid'), 0) AS revenue,
                   COUNT(*) FILTER (WHERE status = 'paid' AND created_at > NOW() - INTERVAL '7 days') AS paid_week
            FROM kids_orders
        """)
        row = cur.fetchone() or {}
        data['orders'] = {k: _num(v) for k, v in row.items()}
        cur.execute("""
            SELECT i.kind, i.title, i.price,
                   COUNT(o.id) FILTER (WHERE o.status = 'paid') AS paid_count
            FROM kids_items i
            LEFT JOIN kids_orders o ON o.item_id = i.id
            GROUP BY i.id
            ORDER BY i.kind, i.id
        """)
        data['items'] = [{'kind': r['kind'], 'title': r['title'], 'price': _num(r['price']),
                          'paid_count': _num(r['paid_count'])} for r in cur.fetchall()]
        cur.execute("""
            SELECT event,
                   COALESCE(SUM(n), 0) AS total,
                   COALESCE(SUM(n) FILTER (WHERE day = CURRENT_DATE), 0) AS today,
                   COALESCE(SUM(n) FILTER (WHERE day > CURRENT_DATE - 7), 0) AS week,
                   COALESCE(SUM(n) FILTER (WHERE day > CURRENT_DATE - 14 AND day <= CURRENT_DATE - 7), 0) AS prev_week
            FROM kids_app_stats GROUP BY event
        """)
        data['app_events'] = {r['event']: {'total': _num(r['total']), 'today': _num(r['today']),
                                           'week': _num(r['week']), 'prev_week': _num(r['prev_week'])}
                              for r in cur.fetchall()}
    except Exception as e:
        logging.error(f"stats api kids error: {e}")
    finally:
        if conn:
            conn.close()
    return data


def _flex_numbers():
    counts = {'accounts': 0, 'active': 0, 'suspended': 0, 'other': 0}
    try:
        from flex_dryclean.app import db as flex_db
        with flex_db() as c:
            for row in c.execute("SELECT subscription_status s, COUNT(*) n FROM businesses GROUP BY subscription_status").fetchall():
                status, n = row['s'] or 'other', row['n']
                counts['accounts'] += n
                counts[status if status in ('active', 'suspended') else 'other'] += n
    except Exception as e:
        logging.error(f"stats api flex error: {e}")
    return counts


@stats_bp.get('/stats/<token>')
def read_only_stats(token):
    if not _token_ok(token):
        abort(404)
    people = visits.summary()
    numbers = ('total', 'today', 'yesterday', 'week', 'prev_week')
    try:
        from kids_world import github_apk_downloads
        apk_github = github_apk_downloads()
    except Exception:
        apk_github = None
    payload = {
        'generated_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        # People, not page opens: one person once per page per day. prev_week is null until two weeks are counted.
        'visits_counted_as': 'unique people per day',
        'visits_since': people['since'],
        'site_visits': {k: people['site'][k] for k in numbers},
        'page_visits': [{k: page[k] for k in ('key', *numbers)} for page in people['pages']],
        'old_home_page_opens': people['old_opens'],
        'kids_world': _kids_numbers(),
        'hurufi_apk_github_downloads': apk_github,
        'flex': _flex_numbers(),
        'contact_requests_waiting': contacts.waiting_count(),
    }
    response = jsonify(payload)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Robots-Tag'] = 'noindex, nofollow'
    return response
