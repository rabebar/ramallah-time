"""Visitors of the public pages, counted as people.

The page itself reports a visit, and only after a sign of a person: a touch, a scroll, a key, or five seconds
with the page on screen. Programs that just download pages never report. One person counts once per page per day
(days start at midnight in Palestine), and the admin's own visits are left out.

No address is stored: `visitor` is a keyed hash that changes every day, so it cannot follow anyone from day to
day. A person who comes back on another day therefore counts again in the week.
Page opens from before this counter stay in join_page_visits and are never mixed in.
"""
import hashlib
import hmac
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from flask import Blueprint, current_app, request, session

visits_bp = Blueprint('visits', __name__)
PAGES = {'home': 'الصفحة الرئيسية', 'flex': 'صفحة FLEX', 'debtflex': 'صفحة DebtFlex', 'lajnaflex': 'صفحة لجنة فليكس', 'kids': 'صفحة عالم الأطفال', 'websites': 'صفحة تصميم المواقع', 'links': 'صفحة الروابط'}
BOTS = ('bot', 'crawl', 'spider', 'slurp', 'preview', 'facebookexternalhit', 'headless', 'python', 'curl', 'wget', 'monitor', 'uptime',
        'phantom', 'selenium', 'puppeteer', 'playwright', 'lighthouse', 'scrap', 'http-client', 'okhttp', 'go-http')
_ready = False


def _connect():
    global _ready
    from database import get_db_connection
    conn = get_db_connection()
    if not _ready:
        with conn.cursor() as cur:
            cur.execute("""CREATE TABLE IF NOT EXISTS site_visitors (
                day DATE NOT NULL, page TEXT NOT NULL, visitor TEXT NOT NULL,
                PRIMARY KEY (day, page, visitor))""")
        conn.commit()
        _ready = True
    return conn


def today():
    return datetime.now(ZoneInfo('Asia/Hebron')).date()


def _visitor(day):
    parts = (day.isoformat(), request.headers.get('CF-Connecting-IP') or request.remote_addr or '',
             request.headers.get('User-Agent') or '', request.headers.get('Accept-Language') or '')
    return hmac.new(str(current_app.secret_key).encode(), '\n'.join(parts).encode(), hashlib.sha256).hexdigest()[:32]


@visits_bp.post('/visit')
def report_visit():
    page = request.headers.get('X-RT-Visit')
    agent = (request.headers.get('User-Agent') or '').lower()
    if (page in PAGES and 'mozilla' in agent and not any(mark in agent for mark in BOTS)
            and request.headers.get('Sec-Fetch-Site', 'same-origin') == 'same-origin' and not session.get('is_superadmin')):
        conn = None
        try:
            day = today()
            conn = _connect()
            with conn.cursor() as cur:
                cur.execute("INSERT INTO site_visitors(day,page,visitor) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING", (day, page, _visitor(day)))
            conn.commit()
        except Exception as e:
            logging.error(f"visit not recorded: {e}")
        finally:
            if conn:
                conn.close()
    return '', 204


def summary():
    """People per page and on the whole site. prev_week is None until this counter has two full weeks behind it."""
    day = today()
    empty = {'total': 0, 'today': 0, 'yesterday': 0, 'week': 0, 'prev_week': None}
    result = {'since': None, 'old_opens': 0, 'site': dict(empty), 'pages': [{'key': k, 'label': v, **empty} for k, v in PAGES.items()]}
    conn = None
    try:
        conn = _connect()
        with conn.cursor() as cur:
            columns = """COUNT(DISTINCT visitor) total,
                COUNT(DISTINCT visitor) FILTER (WHERE day=%(d)s) today,
                COUNT(DISTINCT visitor) FILTER (WHERE day=%(y)s) yesterday,
                COUNT(DISTINCT visitor) FILTER (WHERE day>%(w)s) week,
                COUNT(DISTINCT visitor) FILTER (WHERE day>%(p)s AND day<=%(w)s) prev_week"""
            dates = {'d': day, 'y': day - timedelta(days=1), 'w': day - timedelta(days=7), 'p': day - timedelta(days=14)}
            cur.execute(f"SELECT MIN(day) since,{columns} FROM site_visitors", dates)
            row = dict(cur.fetchone())
            since = row.pop('since')
            comparable = bool(since and since <= day - timedelta(days=13))

            def clean(numbers):
                return {k: (int(numbers[k]) if k != 'prev_week' or comparable else None) for k in empty}
            result['since'] = since.isoformat() if since else None
            result['site'] = clean(row)
            cur.execute(f"SELECT page,{columns} FROM site_visitors GROUP BY page", dates)
            found = {r['page']: clean(r) for r in cur.fetchall()}
            for page in result['pages']:
                page.update(found.get(page['key'], {'prev_week': 0 if comparable else None}))
            cur.execute("SELECT COUNT(*) n FROM join_page_visits WHERE COALESCE(source,'join') IN ('home','join')")
            result['old_opens'] = int(cur.fetchone()['n'])
    except Exception as e:
        logging.error(f"visit numbers unavailable: {e}")
    finally:
        if conn:
            conn.close()
    return result
