# database.py

import os
import psycopg2
from psycopg2.extras import RealDictCursor

DATABASE_URL = os.environ.get('DATABASE_URL')
if DATABASE_URL and DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

def get_db_connection():
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    print("🚀 Checking/Initializing Database Schema...")

    # Homepage visits
    cursor.execute('''CREATE TABLE IF NOT EXISTS join_page_visits (
            id SERIAL PRIMARY KEY,
            source TEXT,
            visited_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')

    # Global application settings controlled by the super admin.
    cursor.execute('''CREATE TABLE IF NOT EXISTS app_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
    for key, value in {
        'payment_account_name': 'RT Studio',
        'payment_wallet_name': '',
        'payment_wallet_number': '',
        'payment_bank_name': '',
        'payment_iban': '',
        'payment_note': 'بعد التحويل، أرسل صورة الإيصال على واتساب وسيتم تأكيد طلبك بعد المراجعة.',
    }.items():
        cursor.execute("""
            INSERT INTO app_settings (setting_key, setting_value)
            VALUES (%s, %s)
            ON CONFLICT (setting_key) DO NOTHING
        """, (key, value))

    # Kids World (عالم الأطفال): platform-owned books (PDF in R2) and apps
    cursor.execute('''CREATE TABLE IF NOT EXISTS kids_items (
            id SERIAL PRIMARY KEY,
            kind TEXT NOT NULL DEFAULT 'book' CHECK(kind IN ('book', 'app')),
            title TEXT NOT NULL,
            description TEXT,
            age_range TEXT,
            price NUMERIC(10,2) NOT NULL DEFAULT 0,
            original_price NUMERIC(10,2),
            cover_key TEXT,
            pdf_key TEXT,
            pdf_name TEXT,
            pdf_size BIGINT,
            app_status TEXT NOT NULL DEFAULT 'coming_soon'
                CHECK(app_status IN ('coming_soon', 'available')),
            app_platforms TEXT,
            app_link TEXT,
            active BOOLEAN NOT NULL DEFAULT TRUE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
    cursor.execute('''CREATE TABLE IF NOT EXISTS kids_orders (
            id SERIAL PRIMARY KEY,
            item_id INTEGER NOT NULL REFERENCES kids_items(id) ON DELETE RESTRICT,
            item_title TEXT NOT NULL,
            amount NUMERIC(10,2) NOT NULL DEFAULT 0,
            customer_name TEXT NOT NULL,
            customer_phone TEXT NOT NULL,
            payment_method TEXT,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK(status IN ('pending', 'paid', 'canceled')),
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            paid_at TIMESTAMP
        )''')
    cursor.execute("CREATE INDEX IF NOT EXISTS ix_kids_orders_created ON kids_orders(created_at DESC)")
    cursor.execute('''CREATE TABLE IF NOT EXISTS kids_downloads (
            id SERIAL PRIMARY KEY,
            token TEXT NOT NULL UNIQUE,
            order_id INTEGER NOT NULL REFERENCES kids_orders(id) ON DELETE CASCADE,
            expires_at TIMESTAMP NOT NULL,
            max_downloads INTEGER NOT NULL DEFAULT 5,
            download_count INTEGER NOT NULL DEFAULT 0,
            last_download_at TIMESTAMP,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')
    cursor.execute('''CREATE TABLE IF NOT EXISTS kids_app_stats (
            event TEXT NOT NULL,
            day DATE NOT NULL DEFAULT CURRENT_DATE,
            n INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (event, day)
        )''')
    print("✅ kids world ready.")

    conn.commit()
    cursor.close()
    conn.close()

def get_app_setting(setting_key, default=None):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT setting_value FROM app_settings WHERE setting_key = %s",
            (setting_key,)
        )
        row = cursor.fetchone()
        return row['setting_value'] if row else default
    finally:
        cursor.close()
        conn.close()

def set_app_setting(setting_key, setting_value):
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO app_settings (setting_key, setting_value, updated_at)
            VALUES (%s, %s, CURRENT_TIMESTAMP)
            ON CONFLICT (setting_key)
            DO UPDATE SET setting_value = EXCLUDED.setting_value,
                          updated_at = CURRENT_TIMESTAMP
        """, (setting_key, str(setting_value)))
        conn.commit()
    finally:
        cursor.close()
        conn.close()

_BOT_MARKERS = ('bot', 'crawl', 'spider', 'slurp', 'preview', 'facebookexternalhit',
                'headless', 'python-requests', 'curl', 'wget', 'monitor', 'uptime')


def _is_bot_request():
    """يتجاهل زيارات محركات البحث وبرامج الفحص الآلي حتى تبقى الأرقام لناس حقيقيين."""
    try:
        from flask import request, has_request_context
        if not has_request_context():
            return False
        ua = (request.headers.get('User-Agent') or '').lower()
        return (not ua) or any(m in ua for m in _BOT_MARKERS)
    except Exception:
        return False


def record_join_visit(source='join'):
    if _is_bot_request():
        return
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("INSERT INTO join_page_visits (source) VALUES (%s)", (source,))
        conn.commit()
    except Exception as e:
        print(f"Join visit record error: {e}")
    finally:
        if conn:
            conn.close()

_HOME_FILTER = "COALESCE(source, 'join') IN ('home', 'join')"


def get_join_visit_stats():
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(f"SELECT COUNT(*) as total FROM join_page_visits WHERE {_HOME_FILTER}")
        total = cursor.fetchone()['total']
        cursor.execute(f"SELECT COUNT(*) as today FROM join_page_visits WHERE {_HOME_FILTER} AND visited_at::date = CURRENT_DATE")
        today = cursor.fetchone()['today']
        cursor.execute(f"SELECT COUNT(*) as week FROM join_page_visits WHERE {_HOME_FILTER} AND visited_at >= NOW() - INTERVAL '7 days'")
        week = cursor.fetchone()['week']
        cursor.execute(f"""
            SELECT COALESCE(source, 'join') as source, COUNT(*) as visits
            FROM join_page_visits
            WHERE {_HOME_FILTER}
            GROUP BY COALESCE(source, 'join')
            ORDER BY visits DESC
        """)
        sources = cursor.fetchall()
        return {'total': total, 'today': today, 'week': week, 'sources': sources}
    except Exception as e:
        print(f"Join visit stats error: {e}")
        return {'total': 0, 'today': 0, 'week': 0, 'sources': []}
    finally:
        if conn:
            conn.close()

init_db()


# صفحات المنتجات اللي بنعدّ زياراتها (المفتاح = source بجدول join_page_visits)
PRODUCT_PAGES = (
    ('flex', 'صفحة FLEX'),
    ('kids', 'صفحة عالم الأطفال'),
    ('websites', 'صفحة تصميم المواقع'),
)


def get_page_visit_stats():
    """زيارات كل صفحة منتج: الإجمالي، اليوم، آخر 7 أيام، والأسبوع اللي قبله."""
    empty = [{'key': k, 'label': label, 'total': 0, 'today': 0, 'week': 0, 'prev_week': 0}
             for k, label in PRODUCT_PAGES]
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT source,
                   COUNT(*) AS total,
                   COUNT(*) FILTER (WHERE visited_at::date = CURRENT_DATE) AS today,
                   COUNT(*) FILTER (WHERE visited_at >= NOW() - INTERVAL '7 days') AS week,
                   COUNT(*) FILTER (WHERE visited_at >= NOW() - INTERVAL '14 days'
                                      AND visited_at < NOW() - INTERVAL '7 days') AS prev_week
            FROM join_page_visits
            WHERE source = ANY(%s)
            GROUP BY source
        """, ([k for k, _ in PRODUCT_PAGES],))
        rows = {r['source']: r for r in cursor.fetchall()}
        for item in empty:
            r = rows.get(item['key'])
            if r:
                for f in ('total', 'today', 'week', 'prev_week'):
                    item[f] = int(r[f] or 0)
        return empty
    except Exception as e:
        print(f"Page visit stats error: {e}")
        return empty
    finally:
        if conn:
            conn.close()
