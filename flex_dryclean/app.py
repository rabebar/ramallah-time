from __future__ import annotations

import hashlib
import hmac
import io
import math
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from functools import wraps
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from zoneinfo import ZoneInfo

from flask import Flask, Response, flash, g, has_app_context, has_request_context, jsonify, redirect, render_template, request, send_file, send_from_directory, session, url_for
from markupsafe import Markup
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from werkzeug.security import check_password_hash, generate_password_hash

from flex_dryclean import pricing


BASE_DIR = Path(__file__).resolve().parent
# Never inside a folder the web server publishes. On Render the persistent disk is /var/data.
DEFAULT_DB_PATH = Path("/var/data/flex.db") if Path("/var/data").is_dir() else BASE_DIR / "flex.db"
DB_PATH = Path(os.getenv("FLEX_DB_PATH", DEFAULT_DB_PATH))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

app = Flask(__name__)
def flex_secret_key():
    """FLEX signs its sessions with its own key, so a FLEX cookie is never valid on the main site."""
    if os.getenv("FLEX_SECRET_KEY"):
        return os.getenv("FLEX_SECRET_KEY")
    main_key = os.getenv("SECRET_KEY")
    if main_key:
        return hmac.new(main_key.encode(), b"flex-session-key-v1", hashlib.sha256).hexdigest()
    if os.getenv("RENDER"):
        raise RuntimeError("SECRET_KEY or FLEX_SECRET_KEY must be set")
    return "local-flex-prototype-key"


app.secret_key = flex_secret_key()
app.config.update(
    SESSION_COOKIE_NAME="flex_session",
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    SESSION_COOKIE_PATH="/flex" if os.getenv("RENDER") else "/",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=bool(os.getenv("RENDER")),
)

SERVICE_CATALOG = [
    ("ملابس", "قميص", "قطعة", 8),
    ("ملابس", "تيشيرت", "قطعة", 7),
    ("ملابس", "قميص بولو", "قطعة", 8),
    ("ملابس", "بلوزة", "قطعة", 9),
    ("ملابس", "كنزة / سويتر", "قطعة", 12),
    ("ملابس", "هودي", "قطعة", 14),
    ("ملابس", "فيست / سترة", "قطعة", 10),
    ("ملابس", "بنطال قماش", "قطعة", 10),
    ("ملابس", "جينز", "قطعة", 10),
    ("ملابس", "شورت", "قطعة", 8),
    ("ملابس", "تنورة", "قطعة", 12),
    ("ملابس", "فستان عادي", "قطعة", 25),
    ("ملابس", "فستان سهرة", "قطعة", 40),
    ("ملابس", "بدلة قطعتان", "قطعة", 30),
    ("ملابس", "بدلة ثلاث قطع", "قطعة", 40),
    ("ملابس", "جاكيت / بليزر", "قطعة", 20),
    ("ملابس", "معطف", "قطعة", 25),
    ("ملابس", "عباءة / جلابية", "قطعة", 20),
    ("ملابس", "ثوب / دشداشة", "قطعة", 15),
    ("ملابس", "وشاح / شال", "قطعة", 7),
    ("ملابس", "ربطة عنق", "قطعة", 6),
    ("مفروشات", "شرشف مفرد", "قطعة", 10),
    ("مفروشات", "شرشف مزدوج", "قطعة", 15),
    ("مفروشات", "غطاء لحاف", "قطعة", 18),
    ("مفروشات", "لحاف مفرد", "قطعة", 25),
    ("مفروشات", "لحاف مزدوج", "قطعة", 35),
    ("مفروشات", "بطانية مفرد", "قطعة", 20),
    ("مفروشات", "بطانية مزدوج", "قطعة", 30),
    ("مفروشات", "كيس وسادة", "قطعة", 5),
    ("مفروشات", "منشفة", "قطعة", 6),
    ("مفروشات", "مفرش طاولة", "قطعة", 15),
    ("سجاد وستائر", "سجاد", "متر مربع", 12),
    ("سجاد وستائر", "موكيت", "متر مربع", 10),
    ("سجاد وستائر", "ستائر خفيفة", "متر", 10),
    ("سجاد وستائر", "ستائر ثقيلة", "متر", 15),
    ("أحذية وحقائب", "حذاء رياضي", "قطعة", 20),
    ("أحذية وحقائب", "حذاء جلدي", "قطعة", 25),
    ("أحذية وحقائب", "حقيبة قماش", "قطعة", 20),
    ("أحذية وحقائب", "حقيبة جلد", "قطعة", 30),
    ("خدمات", "كوي فقط", "قطعة", 5),
    ("خدمات", "غسيل بالكيلو", "كيلو", 10),
]

# Currencies a laundry can bill in. Each laundry picks one; amounts are stored as
# plain numbers in that currency (no conversion between currencies).
CURRENCIES = {
    "ILS": {"name": "شيقل", "symbol": "₪", "decimals": 2},
    "JOD": {"name": "دينار أردني", "symbol": "د.أ", "decimals": 3},
    "KWD": {"name": "دينار كويتي", "symbol": "د.ك", "decimals": 3},
    "SYP": {"name": "ليرة سورية", "symbol": "ل.س", "decimals": 0},
}
DEFAULT_CURRENCY = "ILS"

# Each laundry works on its own clock: Render's servers run on UTC, so every
# timestamp and "today" is computed in the laundry's time zone instead.
CURRENCY_TIMEZONE = {"ILS": "Asia/Hebron", "JOD": "Asia/Amman", "KWD": "Asia/Kuwait", "SYP": "Asia/Damascus"}
DEFAULT_TIMEZONE = CURRENCY_TIMEZONE[DEFAULT_CURRENCY]


def business_timezone_name():
    """Time zone of the signed-in laundry (cached per request), else the default."""
    if not has_request_context():
        return DEFAULT_TIMEZONE
    cached = g.get("business_timezone")
    if cached:
        return cached
    name = DEFAULT_TIMEZONE
    business_id = session.get("business_id")
    if business_id:
        connection = sqlite3.connect(DB_PATH)
        try:
            row = connection.execute("SELECT timezone,currency FROM businesses WHERE id=?", (business_id,)).fetchone()
        except sqlite3.OperationalError:
            row = None
        finally:
            connection.close()
        if row:
            name = row[0] or CURRENCY_TIMEZONE.get(row[1], DEFAULT_TIMEZONE)
    try:
        ZoneInfo(name)
    except Exception:
        name = DEFAULT_TIMEZONE
    g.business_timezone = name
    return name


def local_now():
    """The laundry's wall-clock time, without tzinfo (as stored in the database)."""
    return datetime.now(ZoneInfo(business_timezone_name())).replace(tzinfo=None, microsecond=0)


def local_stamp():
    return local_now().strftime("%Y-%m-%d %H:%M:%S")


def currency_info(code):
    code = code if code in CURRENCIES else DEFAULT_CURRENCY
    info = CURRENCIES[code]
    decimals = info["decimals"]
    return {
        "currency": code,
        "currency_name": info["name"],
        "currency_symbol": info["symbol"],
        "currency_decimals": decimals,
        "currency_step": "1" if decimals == 0 else "0." + "0" * (decimals - 1) + "1",
    }


GARMENT_TREATMENTS = (
    ("غسيل وكوي", 1.00),
    ("غسيل فقط", 0.75),
    ("كوي فقط", 0.55),
    ("تنظيف جاف", 1.25),
)


def service_catalog_rows():
    rows = []
    for category, name, unit, price in SERVICE_CATALOG:
        if category == "ملابس":
            for treatment, factor in GARMENT_TREATMENTS:
                calculated_price = round(max(price * factor, 1) * 2) / 2
                rows.append((category, name, treatment, unit, calculated_price))
        else:
            rows.append((category, name, "حسب الوصف", unit, price))
    return rows


def requested_due_date():
    """Read a delivery date in the explicit day/month/year order used by FLEX."""
    if not request.form.get("due_day") and not request.form.get("due_date"):
        return None
    if not any(request.form.get(name) for name in ("due_day", "due_month", "due_year", "due_time")):
        return (request.form.get("due_date") or "").strip() or None
    day = int(request.form.get("due_day") or 0)
    month = int(request.form.get("due_month") or 0)
    year = int(request.form.get("due_year") or 0)
    time_value = (request.form.get("due_time") or "00:00").strip()
    hour, minute = (int(part) for part in time_value.split(":", 1))
    value = datetime(year, month, day, hour, minute)
    return value.strftime("%Y-%m-%dT%H:%M")


@contextmanager
def db():
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    connection.create_function("local_now", 0, local_stamp)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def delete_business_account(connection, business_id):
    """Permanently remove one FLEX tenant and all of its operational data."""
    order_ids = [
        row[0] for row in connection.execute(
            "SELECT id FROM orders WHERE business_id=?", (business_id,)
        ).fetchall()
    ]
    if order_ids:
        placeholders = ",".join("?" for _ in order_ids)
        connection.execute(f"DELETE FROM order_items WHERE order_id IN ({placeholders})", order_ids)
        connection.execute(f"DELETE FROM payments WHERE order_id IN ({placeholders})", order_ids)
        connection.execute(f"DELETE FROM order_deliveries WHERE order_id IN ({placeholders})", order_ids)
    phones = [row[0] for row in connection.execute("SELECT phone FROM users WHERE business_id=?", (business_id,))]
    for phone in phones:
        connection.execute("DELETE FROM login_failures WHERE phone=?", (phone,))
    for table in ("business_logos", "orders", "customers", "services", "expenses", "audit_log", "cash_days", "flex_claims", "users"):
        connection.execute(f"DELETE FROM {table} WHERE business_id=?", (business_id,))
    return connection.execute("DELETE FROM businesses WHERE id=?", (business_id,)).rowcount


SERVICE_CLEANUP_SQL = (
    "UPDATE services SET treatment='غسيل وكوي' WHERE category='ملابس' AND (treatment IS NULL OR treatment='' OR treatment='حسب الوصف')",
    "UPDATE services SET name='بنطال قماش' WHERE category='ملابس' AND name='بنطال'",
    "UPDATE services SET name='فستان عادي' WHERE category='ملابس' AND name='فستان'",
    "UPDATE services SET name='جاكيت / بليزر' WHERE category='ملابس' AND name='جاكيت'",
    "UPDATE services SET category='سجاد وستائر' WHERE name='سجاد' AND category='مفروشات'",
    "UPDATE services SET active=0 WHERE category='خدمات' AND name='كوي فقط'",
)


def run_once(connection, key):
    """True the first time a named data migration runs; it is then recorded in settings."""
    marker = f"migration:{key}"
    if connection.execute("SELECT 1 FROM settings WHERE key=?", (marker,)).fetchone():
        return False
    connection.execute("INSERT INTO settings(key,value) VALUES(?,?)", (marker, datetime.now().isoformat(timespec="seconds")))
    return True


def init_db():
    schema = """
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS businesses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT,
        address TEXT,
        invoice_note TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL,
        full_name TEXT NOT NULL,
        phone TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'owner',
        active INTEGER NOT NULL DEFAULT 1,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(business_id) REFERENCES businesses(id)
    );
    CREATE TABLE IF NOT EXISTS services (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL,
        name TEXT NOT NULL,
        treatment TEXT NOT NULL DEFAULT 'حسب الوصف',
        unit TEXT NOT NULL DEFAULT 'قطعة',
        price REAL NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1,
        sort_order INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS customers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT NOT NULL UNIQUE,
        address TEXT,
        notes TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_no TEXT UNIQUE,
        customer_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'مستلم',
        due_date TEXT,
        subtotal REAL NOT NULL DEFAULT 0,
        discount REAL NOT NULL DEFAULT 0,
        total REAL NOT NULL DEFAULT 0,
        paid REAL NOT NULL DEFAULT 0,
        payment_method TEXT NOT NULL DEFAULT 'نقدي',
        notes TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        delivered_at TEXT,
        FOREIGN KEY(customer_id) REFERENCES customers(id)
    );
    CREATE TABLE IF NOT EXISTS order_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL,
        service_id INTEGER,
        service_name TEXT NOT NULL,
        quantity REAL NOT NULL DEFAULT 1,
        unit TEXT NOT NULL,
        unit_price REAL NOT NULL,
        line_total REAL NOT NULL,
        item_note TEXT,
        FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS order_deliveries (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL,
        order_id INTEGER NOT NULL,
        batch INTEGER NOT NULL,
        order_item_id INTEGER NOT NULL,
        service_name TEXT NOT NULL,
        unit TEXT NOT NULL,
        quantity REAL NOT NULL,
        delivered_at TEXT NOT NULL,
        FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE
    );
    CREATE INDEX IF NOT EXISTS order_deliveries_order ON order_deliveries(order_id);
    CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        expense_date TEXT NOT NULL,
        category TEXT NOT NULL,
        amount REAL NOT NULL,
        note TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL,
        amount REAL NOT NULL,
        payment_method TEXT NOT NULL DEFAULT 'نقدي',
        paid_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        note TEXT,
        FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS cash_closings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        closing_date TEXT NOT NULL UNIQUE,
        opening_cash REAL NOT NULL DEFAULT 0,
        actual_cash REAL,
        note TEXT,
        closed_at TEXT
    );
    CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event_type TEXT NOT NULL,
        summary TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS business_logos (
        business_id INTEGER PRIMARY KEY,
        image BLOB NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY(business_id) REFERENCES businesses(id)
    );
    CREATE TABLE IF NOT EXISTS login_failures (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        phone TEXT NOT NULL,
        failed_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS cash_days (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_id INTEGER NOT NULL,
        closing_date TEXT NOT NULL,
        opening_cash REAL NOT NULL DEFAULT 0,
        actual_cash REAL,
        total_received REAL NOT NULL DEFAULT 0,
        cash_received REAL NOT NULL DEFAULT 0,
        non_cash_received REAL NOT NULL DEFAULT 0,
        expense_total REAL NOT NULL DEFAULT 0,
        expected_cash REAL NOT NULL DEFAULT 0,
        cash_difference REAL NOT NULL DEFAULT 0,
        note TEXT,
        closed_at TEXT,
        UNIQUE(business_id,closing_date),
        FOREIGN KEY(business_id) REFERENCES businesses(id)
    );
    """
    with db() as connection:
        connection.executescript(schema)
        connection.executescript(pricing.TABLES)
        business_columns = {row[1] for row in connection.execute("PRAGMA table_info(businesses)")}
        if "subscription_status" not in business_columns:
            connection.execute("ALTER TABLE businesses ADD COLUMN subscription_status TEXT NOT NULL DEFAULT 'active'")
        if "subscription_end" not in business_columns:
            connection.execute("ALTER TABLE businesses ADD COLUMN subscription_end TEXT")
        if "last_seen" not in business_columns:
            connection.execute("ALTER TABLE businesses ADD COLUMN last_seen TEXT")
        if "setup_paid" not in business_columns:
            connection.execute("ALTER TABLE businesses ADD COLUMN setup_paid INTEGER NOT NULL DEFAULT 1")
        if "currency" not in business_columns:
            connection.execute(f"ALTER TABLE businesses ADD COLUMN currency TEXT NOT NULL DEFAULT '{DEFAULT_CURRENCY}'")
        if "timezone" not in business_columns:
            connection.execute("ALTER TABLE businesses ADD COLUMN timezone TEXT")
        if "printer_type" not in business_columns:
            connection.execute("ALTER TABLE businesses ADD COLUMN printer_type TEXT NOT NULL DEFAULT 'a4'")
        cash_day_columns = {row[1] for row in connection.execute("PRAGMA table_info(cash_days)")}
        for column in ("total_received", "cash_received", "non_cash_received", "expense_total", "expected_cash", "cash_difference"):
            if column not in cash_day_columns:
                connection.execute(f"ALTER TABLE cash_days ADD COLUMN {column} REAL NOT NULL DEFAULT 0")
        for table in ("services", "customers", "orders", "expenses", "payments", "audit_log"):
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
            if "business_id" not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN business_id INTEGER")
        item_columns = {row[1] for row in connection.execute("PRAGMA table_info(order_items)")}
        if "delivered_qty" not in item_columns:
            connection.execute("ALTER TABLE order_items ADD COLUMN delivered_qty REAL NOT NULL DEFAULT 0")
        # Orders handed over before partial delivery existed were handed over in full.
        if run_once(connection, "delivered_qty_backfill_v1"):
            connection.execute("UPDATE order_items SET delivered_qty=quantity WHERE order_id IN (SELECT id FROM orders WHERE status='تم التسليم')")
        # Name of the worker who recorded it; NULL = the owner.
        for table in ("orders", "payments"):
            if "created_by" not in {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN created_by TEXT")
        # ready_at: the pieces in the shop are ready (also after part of a ready order was taken). location: which stand they hang on.
        order_columns = {row[1] for row in connection.execute("PRAGMA table_info(orders)")}
        for column in ("ready_at", "location", "quick_token", "ready_msg_at"):  # quick_token: one quick order per tap. ready_msg_at: "your order is ready" was opened in WhatsApp
            if column not in order_columns:
                connection.execute(f"ALTER TABLE orders ADD COLUMN {column} TEXT")
        # Name stickers: how this laundry prints them, and the first unused sticker on its A4 sheet.
        for column, kind in (("label_kind", "TEXT"), ("label_sheet", "TEXT"), ("label_width", "REAL"), ("label_height", "REAL"),
                             ("label_next", "INTEGER NOT NULL DEFAULT 1")):
            if column not in business_columns:
                connection.execute(f"ALTER TABLE businesses ADD COLUMN {column} {kind}")
        if "trial_started_at" not in business_columns:
            connection.execute("ALTER TABLE businesses ADD COLUMN trial_started_at TEXT")
        customer_columns = {row[1] for row in connection.execute("PRAGMA table_info(customers)")}
        if "display_phone" not in customer_columns:
            connection.execute("ALTER TABLE customers ADD COLUMN display_phone TEXT")
        if "address" not in customer_columns:
            connection.execute("ALTER TABLE customers ADD COLUMN address TEXT")
        if "deleted_at" not in customer_columns:  # set = removed from the directory, kept for old orders and accounts
            connection.execute("ALTER TABLE customers ADD COLUMN deleted_at TEXT")
        service_columns = {row[1] for row in connection.execute("PRAGMA table_info(services)")}
        if "treatment" not in service_columns:
            connection.execute("ALTER TABLE services ADD COLUMN treatment TEXT NOT NULL DEFAULT 'حسب الوصف'")
        # Old catalog names are tidied once. After that, each laundry's own price list is
        # theirs: a deploy never renames, re-enables, disables or re-adds their services.
        if run_once(connection, "services_cleanup_v1"):
            for sql in SERVICE_CLEANUP_SQL:
                connection.execute(sql)
        for sql in SERVICE_CLEANUP_SQL:
            connection.execute(sql + " AND business_id IS NULL")
        for sort_order, service in enumerate(service_catalog_rows()):
            category, name, treatment, unit, price = service
            connection.execute(
                """INSERT INTO services(category,name,treatment,unit,price,sort_order)
                   SELECT ?,?,?,?,?,? WHERE NOT EXISTS (
                       SELECT 1 FROM services WHERE business_id IS NULL AND category=? AND name=? AND treatment=?
                   )""",
                (category, name, treatment, unit, price, sort_order, category, name, treatment),
            )
        if run_once(connection, "business_catalog_backfill_v1"):
            business_ids = [row[0] for row in connection.execute("SELECT id FROM businesses")]
            for business_id in business_ids:
                for sort_order, service in enumerate(service_catalog_rows()):
                    category, name, treatment, unit, price = service
                    connection.execute(
                        """INSERT INTO services(business_id,category,name,treatment,unit,price,sort_order)
                           SELECT ?,?,?,?,?,?,? WHERE NOT EXISTS (
                               SELECT 1 FROM services WHERE business_id=? AND category=? AND name=? AND treatment=?
                           )""",
                        (business_id, category, name, treatment, unit, price, sort_order, business_id, category, name, treatment),
                    )


def today():
    return local_now().date().isoformat()


def form_number(name, default=0.0, source=None):
    """Read a number from the form; None when it is missing-but-required or not a finite number."""
    raw = (source if source is not None else request.form.get(name, ""))
    raw = str(raw if raw is not None else "").strip().replace(",", ".")
    if raw == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


PRINTER_TYPES = {"a4": "ورق A4", "80": "طابعة إيصالات حرارية 80مم", "58": "طابعة إيصالات حرارية 58مم"}


def barcode_svg(value):
    """A real, scannable Code 128 barcode of the order number, as inline SVG that scales to its box."""
    import barcode

    modules = barcode.Code128(str(value)).build()[0]
    quiet = 10
    bars = []
    i = 0
    while i < len(modules):
        if modules[i] == "1":
            j = i
            while j < len(modules) and modules[j] == "1":
                j += 1
            bars.append(f'<rect x="{quiet + i}" y="0" width="{j - i}" height="40"/>')
            i = j
        else:
            i += 1
    width = len(modules) + 2 * quiet
    return Markup(
        f'<svg class="order-barcode" role="img" aria-label="{value}" viewBox="0 0 {width} 40" '
        f'preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg">'
        f'<rect width="{width}" height="40" fill="#fff"/><g fill="#000">{"".join(bars)}</g></svg>'
    )


def money(value, decimals=None):
    if decimals is None:
        decimals = g.get("currency_decimals", CURRENCIES[DEFAULT_CURRENCY]["decimals"]) if has_app_context() else 2
    return f"{float(value or 0):,.{int(decimals)}f}"


def qty(value):
    """Quantity without a pointless .0 (5 pieces, 2.5 kilos)."""
    return f"{float(value or 0):.3f}".rstrip("0").rstrip(".")


def date_dmy(value):
    """Display stored ISO dates consistently as day/month/year."""
    raw = str(value or "").strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw)
    return f"{match.group(3)}/{match.group(2)}/{match.group(1)}" if match else raw


def datetime_dmy(value):
    raw = str(value or "").strip()
    formatted = date_dmy(raw)
    time_match = re.search(r"[T ](\d{2}:\d{2})", raw)
    return f"{formatted} · {time_match.group(1)}" if time_match else formatted


def requested_calendar_date(prefix, fallback=None):
    """Build a validated ISO date from explicit day/month/year inputs."""
    if not any(request.form.get(f"{prefix}_{part}") for part in ("day", "month", "year")):
        return (request.form.get(prefix) or fallback or today()).strip()
    value = date(
        int(request.form.get(f"{prefix}_year") or 0),
        int(request.form.get(f"{prefix}_month") or 0),
        int(request.form.get(f"{prefix}_day") or 0),
    )
    return value.isoformat()


# International dialing codes accepted for laundry owners and their customers.
PHONE_PREFIXES = (
    ("970", "فلسطين"),
    ("972", "فلسطين / الداخل"),
    ("962", "الأردن"),
    ("965", "الكويت"),
    ("963", "سوريا"),
)
CURRENCY_PHONE_PREFIX = {"ILS": "970", "JOD": "962", "KWD": "965", "SYP": "963"}


def normalized_phone(prefix, local_phone):
    digits = re.sub(r"\D", "", local_phone or "").lstrip("0")
    code = re.sub(r"\D", "", str(prefix or ""))
    if code.startswith("00"):
        code = code[2:]
    country = code if code in dict(PHONE_PREFIXES) else "970"
    return f"+{country}{digits}", digits


def password_problem(password, confirmation):
    """Return an Arabic error message, or None when the password is acceptable."""
    strong = (
        len(password) >= 12
        and re.search(r"[A-Z]", password)
        and re.search(r"[A-Za-z]", password)
        and re.search(r"\d", password)
    )
    if not strong:
        return "كلمة المرور يجب أن تكون 12 خانة على الأقل وتضم حرفاً ورقماً وحرفاً إنجليزياً كبيراً."
    if password != confirmation:
        return "كلمتا المرور غير متطابقتين. يرجى كتابتها مرة أخرى بالشكل نفسه."
    return None


LOGIN_LOCK_ATTEMPTS = 8
LOGIN_LOCK_MINUTES = 15
IP_LOCK_ATTEMPTS = 30
SIGNUPS_PER_IP_PER_DAY = 5


def client_ip():
    """The visitor's address. Render sits behind Cloudflare, which sets CF-Connecting-IP itself."""
    return (request.headers.get("CF-Connecting-IP") or request.remote_addr or "unknown")[:64]


def login_locked(connection, phone, limit=LOGIN_LOCK_ATTEMPTS, minutes=LOGIN_LOCK_MINUTES):
    since = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    count = connection.execute(
        "SELECT COUNT(*) FROM login_failures WHERE phone=? AND failed_at>=?", (phone, since)
    ).fetchone()[0]
    return count >= limit


def record_attempt(connection, *keys):
    stamp = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec="seconds")
    for key in dict.fromkeys(k for k in keys if k):
        connection.execute("INSERT INTO login_failures(phone,failed_at) VALUES(?,?)", (key, stamp))


def password_fingerprint(password_hash):
    """Changes whenever the password changes, so older sessions stop working."""
    return hmac.new(app.secret_key.encode(), (password_hash or "").encode(), hashlib.sha256).hexdigest()[:20]


def temporary_password():
    """A one-time password that meets the sign-up rules: 12+ chars, a capital, a letter and digits."""
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    return "Flex" + secrets.choice(letters) + "".join(secrets.choice("23456789") for _ in range(4)) + "".join(
        secrets.choice("abcdefghjkmnpqrstuvwxyz") for _ in range(4))


def reset_owner_password(connection, business_id):
    """Give the laundry owner a new temporary password and clear any login lock. Returns it, or None."""
    owner = connection.execute(
        "SELECT id,phone FROM users WHERE business_id=? ORDER BY CASE role WHEN 'owner' THEN 0 ELSE 1 END,id LIMIT 1",
        (business_id,),
    ).fetchone()
    if not owner:
        return None
    password = temporary_password()
    connection.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), owner["id"]))
    connection.execute("DELETE FROM login_failures WHERE phone=?", (owner["phone"],))
    return password


def create_business_account(connection, business_name, full_name, phone, currency, password_hash):
    """A new laundry with its owner and the ready price list, waiting for activation."""
    business_id = connection.execute(
        "INSERT INTO businesses(name,phone,subscription_status,setup_paid,currency,timezone) VALUES(?,?,'pending',0,?,?)",
        (business_name, phone, currency, CURRENCY_TIMEZONE[currency]),
    ).lastrowid
    user_id = connection.execute(
        "INSERT INTO users(business_id,full_name,phone,password_hash) VALUES(?,?,?,?)",
        (business_id, full_name, phone, password_hash),
    ).lastrowid
    connection.execute(
        """INSERT INTO services(business_id,category,name,treatment,unit,price,sort_order)
           SELECT ?,category,name,treatment,unit,price,sort_order FROM services WHERE business_id IS NULL""", (business_id,))
    return business_id, user_id


app.jinja_env.filters["money"] = money
app.jinja_env.filters["qty"] = qty
app.jinja_env.filters["barcode"] = barcode_svg
app.jinja_env.filters["date_dmy"] = date_dmy
app.jinja_env.filters["datetime_dmy"] = datetime_dmy


def current_business_id():
    return session.get("business_id")


STAFF_LIMIT = 1  # worker accounts per laundry, besides the owner's
# The laundry's own details and accounts. A worker can do everything else.
OWNER_ENDPOINTS = {
    "business_settings", "save_business_settings", "save_business_logo", "delete_business_logo",
    "change_password", "create_staff", "manage_staff",
    "subscription_pay", "subscription_claim", "cancel_claim", "payment_qr",
}
# Open even when the subscription has ended: this is where it is renewed.
SUBSCRIPTION_ENDPOINTS = {"subscription", "subscription_pay", "subscription_claim", "cancel_claim", "payment_qr"}


def staff_name():
    """The signed-in worker's name, or None for the owner."""
    return g.get("staff_name")


def business_profile(connection):
    business_id = current_business_id()
    row = connection.execute("SELECT * FROM businesses WHERE id=?", (business_id,)).fetchone() if business_id else None
    if not row:
        profile = {"business_name": "FLEX", "business_phone": "", "business_address": "", "invoice_note": "", "printer_type": "a4"}
        profile.update(currency_info(DEFAULT_CURRENCY))
    else:
        profile = {"business_name": row["name"], "business_phone": row["phone"] or "", "business_address": row["address"] or "",
                   "invoice_note": row["invoice_note"] or "", "printer_type": row["printer_type"] if row["printer_type"] in PRINTER_TYPES else "a4"}
        profile.update(currency_info(row["currency"]))
        logo = connection.execute("SELECT updated_at FROM business_logos WHERE business_id=?", (business_id,)).fetchone()
        profile["logo_version"] = re.sub(r"\D", "", logo["updated_at"]) if logo else ""
    profile.setdefault("logo_version", "")
    g.currency_decimals = profile["currency_decimals"]
    return profile


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def safe_cells(values):
    """Text that starts like a formula is stored as plain text, so Excel never runs it."""
    return ["'" + value if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") else value for value in values]


@app.before_request
def block_cross_site_posts():
    """Refuse a form sent from another site (or another rtstudio.store sub-site) with the owner's cookie."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    source = request.headers.get("Origin") or request.headers.get("Referer")
    if not source:
        return None
    from urllib.parse import urlsplit
    if urlsplit(source).netloc.lower() != request.host.lower():
        return ("طلب مرفوض.", 403)
    return None


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
    return response


@app.before_request
def enforce_business_subscription():
    if not session.get("user_id"):
        return None
    business_timezone_name()
    if request.endpoint in {"logout", "static", "service_worker", "health"}:
        return None
    with db() as connection:
        user = connection.execute("SELECT password_hash,role,full_name FROM users WHERE id=? AND business_id=? AND active=1",
                                  (session.get("user_id"), current_business_id())).fetchone()
    if not user or session.get("pw") != password_fingerprint(user["password_hash"]):
        session.clear()
        flash("انتهت الجلسة. سجّل الدخول من جديد.", "error")
        return redirect(url_for("login"))
    g.staff_name = None if user["role"] == "owner" else user["full_name"]
    if g.staff_name and request.endpoint in OWNER_ENDPOINTS:
        flash("هذه الصفحة لصاحب المغسلة فقط.", "error")
        return redirect(url_for("dashboard"))
    if request.endpoint in SUBSCRIPTION_ENDPOINTS:
        return None
    with db() as connection:
        business = connection.execute(
            "SELECT subscription_status,subscription_end FROM businesses WHERE id=?",
            (current_business_id(),),
        ).fetchone()
        if not business:
            session.clear()
            return redirect(url_for("login"))
        expired = False
        if business["subscription_end"]:
            try:
                expired = datetime.fromisoformat(business["subscription_end"]) < datetime.now()
            except ValueError:
                expired = True
        if business["subscription_status"] != "active" or expired:
            if expired and business["subscription_status"] == "active":
                connection.execute(
                    "UPDATE businesses SET subscription_status='expired' WHERE id=?",
                    (current_business_id(),),
                )
            return redirect(url_for("subscription"))
    return None


MISSING_HINTS = {
    "الطلب غير موجود": "تم حذف هذا الطلب أو أنه انتهى.",
    "الزبون غير موجود": "تم حذف ملف هذا الزبون.",
}


def message_page(title, hint=None):
    return render_template("message.html", title=title, hint=hint or MISSING_HINTS.get(title, "يرجى العودة إلى الصفحة الرئيسية والمحاولة مرة أخرى."))


@app.errorhandler(404)
def page_missing(_error):
    if request.path.startswith(("/api/", "/static/")):
        return jsonify(ok=False), 404
    return message_page("الصفحة غير موجودة"), 404


RENEW_NOTICE_DAYS = 3


def days_to(end):
    try:
        return (datetime.fromisoformat(end).date() - datetime.now().date()).days
    except (TypeError, ValueError):
        return None


def subscription_notice(connection):
    """The strip on top of every page: the subscription ends within days, or a payment waits for confirmation. Owner only."""
    if not session.get("user_id") or staff_name() or request.endpoint in SUBSCRIPTION_ENDPOINTS:
        return None
    row = connection.execute("SELECT subscription_status,subscription_end,setup_paid,trial_started_at FROM businesses WHERE id=?", (current_business_id(),)).fetchone()
    left = days_to(row["subscription_end"]) if row and row["subscription_status"] == "active" else None
    if left is None or left > RENEW_NOTICE_DAYS:
        return None
    waiting = connection.execute("SELECT 1 FROM flex_claims WHERE business_id=? AND status='waiting'", (current_business_id(),)).fetchone()
    when = "اليوم" if left <= 0 else "غدًا" if left == 1 else "بعد يومين" if left == 2 else f"بعد {left} أيام"
    return {"when": when, "trial": bool(row["trial_started_at"] and not row["setup_paid"]), "waiting": bool(waiting)}


@app.context_processor
def inject_business_profile():
    with db() as connection:
        profile = business_profile(connection)
        deliveries_count = 0
        if session.get("user_id") and current_business_id():
            try:
                deliveries_count = sum(1 for r in today_deliveries(connection, current_business_id()) if r["status"] != "تم التسليم")
            except sqlite3.Error:
                deliveries_count = 0
        notice = subscription_notice(connection)
    return {
        "subscription_notice": notice,
        "deliveries_count": deliveries_count,
        "staff_name": staff_name(),
        "business": profile,
        "current_date": today(),
        "phone_prefixes": PHONE_PREFIXES,
        "default_phone_prefix": CURRENCY_PHONE_PREFIX.get(profile["currency"], "970"),
    }


@app.get("/login")
def login():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.post("/login")
def login_post():
    raw_phone = re.sub(r"[^0-9+]", "", request.form.get("phone", ""))
    phone, _ = normalized_phone(request.form.get("phone_prefix", "00970"), raw_phone)
    ip_key = "ip:" + client_ip()
    locked_message = f"محاولات دخول خاطئة كثيرة. حاول مرة أخرى بعد {LOGIN_LOCK_MINUTES} دقيقة، أو تواصل مع RT Studio."
    with db() as connection:
        if login_locked(connection, phone) or login_locked(connection, ip_key, IP_LOCK_ATTEMPTS):
            flash(locked_message, "error")
            return redirect(url_for("login"))
        user = connection.execute("SELECT * FROM users WHERE phone=? AND active=1", (phone,)).fetchone()
        if not user:
            user = connection.execute("SELECT * FROM users WHERE phone=? AND active=1", (raw_phone,)).fetchone()
        if user and user["phone"] != phone and login_locked(connection, user["phone"]):
            flash(locked_message, "error")
            return redirect(url_for("login"))
        if not user or not check_password_hash(user["password_hash"], request.form.get("password", "")):
            record_attempt(connection, phone, user["phone"] if user else None, ip_key)
            connection.execute(
                "DELETE FROM login_failures WHERE failed_at<?",
                ((datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)).isoformat(timespec="seconds"),),
            )
            user = None
        else:
            connection.execute("DELETE FROM login_failures WHERE phone IN (?,?)", (phone, user["phone"]))
    if not user:
        flash("رقم الهاتف أو كلمة المرور غير صحيحة.", "error")
        return redirect(url_for("login"))
    session.clear()
    session.permanent = True
    session["user_id"] = user["id"]
    session["business_id"] = user["business_id"]
    session["role"] = user["role"]
    session["pw"] = password_fingerprint(user["password_hash"])
    with db() as connection:
        connection.execute(
            "UPDATE businesses SET last_seen=? WHERE id=?",
            (local_now().isoformat(timespec="seconds"), user["business_id"]),
        )
        business = connection.execute(
            "SELECT subscription_status,subscription_end FROM businesses WHERE id=?",
            (user["business_id"],),
        ).fetchone()
    if not business or business["subscription_status"] != "active":
        return redirect(url_for("subscription"))
    return redirect(url_for("dashboard"))


@app.get("/register")
def register():
    return render_template("register.html", currencies=CURRENCIES, currency_prefixes=CURRENCY_PHONE_PREFIX)


@app.post("/register")
def register_post():
    business_name = request.form.get("business_name", "").strip()
    full_name = request.form.get("full_name", "").strip()
    phone, local_phone = normalized_phone(request.form.get("phone_prefix", "00970"), request.form.get("phone", ""))
    password = request.form.get("password", "")
    currency = request.form.get("currency", DEFAULT_CURRENCY)
    if currency not in CURRENCIES:
        currency = DEFAULT_CURRENCY
    if not business_name or not full_name or len(local_phone) < 8:
        flash("أكمل البيانات: اسم المغسلة واسم صاحبها ورقم هاتف صحيح.", "error")
        return redirect(url_for("register"))
    problem = password_problem(password, request.form.get("password_confirm", ""))
    if problem:
        flash(problem, "error")
        return redirect(url_for("register"))
    with db() as connection:
        signup_key = "signup:" + client_ip()
        if login_locked(connection, signup_key, SIGNUPS_PER_IP_PER_DAY, 24 * 60):
            flash("تم إنشاء حسابات كثيرة من هذا الجهاز اليوم. تواصل مع RT Studio على واتساب.", "error")
            return redirect(url_for("register"))
        if connection.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
            flash("رقم الهاتف مسجل مسبقًا.", "error")
            return redirect(url_for("register"))
        password_hash = generate_password_hash(password)
        business_id, user_id = create_business_account(connection, business_name, full_name, phone, currency, password_hash)
        record_attempt(connection, signup_key)
    session.clear()
    session["user_id"] = user_id
    session["business_id"] = business_id
    session["role"] = "owner"
    session["pw"] = password_fingerprint(password_hash)
    flash("تم إنشاء الحساب. يصبح البرنامج جاهزًا بعد تأكيد الاشتراك من RT Studio.", "success")
    return redirect(url_for("subscription"))


def pay_month():
    months = request.values.get("months", type=int)
    return months if months in pricing.MONTHS else None


@app.get("/subscription")
@login_required
def subscription():
    with db() as connection:
        business = connection.execute("SELECT * FROM businesses WHERE id=?", (current_business_id(),)).fetchone()
        quote = pricing.quote(connection, current_business_id())
        claim = connection.execute("SELECT * FROM flex_claims WHERE business_id=? ORDER BY id DESC LIMIT 1", (current_business_id(),)).fetchone()
    trial = bool(business["trial_started_at"] and not business["setup_paid"])
    return render_template("subscription.html", subscription=business, quote=quote, trial=trial, left=days_to(business["subscription_end"]),
                           claim=claim if claim and claim["status"] in ("waiting", "rejected") else None, claim_link=claim_whatsapp(business, claim) if claim else "",
                           help_link=rt_whatsapp(f"مرحبا، بدي أسأل عن اشتراك FLEX. المغسلة: {business['name']}"))


def rt_whatsapp(text):
    from urllib.parse import quote
    return f"https://wa.me/{pricing.WHATSAPP}?text={quote(text)}"


def claim_whatsapp(business, claim):
    plan = pricing.plan_name(claim["months"]) + (" مع رسوم التأسيس" if claim["setup"] else "")
    return rt_whatsapp(f"مرحبا، حوّلت {pricing.show(claim['amount'], claim['currency'], word=True)} لاشتراك FLEX.\n"
                       f"المغسلة: {business['name']}\nالاشتراك: {plan}\nرمز التحويل: {pricing.transfer_code(business['id'])}")


@app.get("/subscription/pay")
@login_required
def subscription_pay():
    months = pay_month()
    if not months:
        return redirect(url_for("subscription"))
    with db() as connection:
        business = connection.execute("SELECT id,name,subscription_status FROM businesses WHERE id=?", (current_business_id(),)).fetchone()
        if business["subscription_status"] == "suspended" or connection.execute(
                "SELECT 1 FROM flex_claims WHERE business_id=? AND status='waiting'", (current_business_id(),)).fetchone():
            return redirect(url_for("subscription"))
        quote = pricing.quote(connection, current_business_id())
        # instant transfer works inside Palestine only
        details = pricing.payment_details(connection) if quote["currency"] == "ILS" else None
    plan = next(plan for plan in quote["plans"] if plan["months"] == months)
    text = (f"مرحبا، بدي أدفع اشتراك FLEX: {plan['name']}{' مع رسوم التأسيس' if quote['setup'] else ''}، {pricing.show(plan['total'], quote['currency'], word=True)}.\n"
            f"المغسلة: {business['name']}")
    claim = {"months": months, "setup": bool(quote["setup"]), "amount": plan["total"], "currency": quote["currency"]}
    return render_template("subscription_pay.html", quote=quote, plan=plan, details=details, code=pricing.transfer_code(business["id"]),
                           iban=pricing.spaced(details["iban"]) if details else "", ask_link=rt_whatsapp(text), claim_link=claim_whatsapp(business, claim))


@app.post("/subscription/claim")
@login_required
def subscription_claim():
    """The owner says the money was sent. Nothing is switched on here: RT Studio does that after seeing the money."""
    months = pay_month()
    if not months:
        return redirect(url_for("subscription"))
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        business_id = current_business_id()
        quote = pricing.quote(connection, business_id)
        waiting = connection.execute("SELECT 1 FROM flex_claims WHERE business_id=? AND status='waiting'", (business_id,)).fetchone()
        suspended = connection.execute("SELECT 1 FROM businesses WHERE id=? AND subscription_status='suspended'", (business_id,)).fetchone()
        if not waiting and not suspended and quote["currency"] == "ILS" and pricing.payment_details(connection):
            plan = next(plan for plan in quote["plans"] if plan["months"] == months)
            connection.execute("INSERT INTO flex_claims(business_id,months,setup,amount,currency,created_at) VALUES(?,?,?,?,?,local_now())",
                               (business_id, months, int(bool(quote["setup"])), plan["total"], quote["currency"]))
    return redirect(url_for("subscription"))


@app.post("/subscription/claim/cancel")
@login_required
def cancel_claim():
    with db() as connection:
        connection.execute("UPDATE flex_claims SET status='cancelled',decided_at=local_now() WHERE business_id=? AND status='waiting'", (current_business_id(),))
    return redirect(url_for("subscription"))


@app.get("/subscription/qr.png")
@login_required
def payment_qr():
    with db() as connection:
        row = connection.execute("SELECT qr FROM rt_payment_details WHERE id=1").fetchone()
    if not row or not row["qr"]:
        return ("", 404)
    return Response(row["qr"], mimetype="image/png", headers={"Cache-Control": "no-store"})


@app.template_filter("pay")
def pay_amount(value, currency="USD", word=False):
    return pricing.show(value, currency, word)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
@login_required
def dashboard():
    business_id = current_business_id()
    selected_date = request.args.get("date", today())
    query = request.args.get("q", "").strip()
    selected_customer_id = request.args.get("customer", type=int)
    with db() as connection:
        services = connection.execute(
            "SELECT * FROM services WHERE business_id=? AND active=1 ORDER BY category,sort_order,id", (business_id,)
        ).fetchall()
        selected_customer = connection.execute(
            "SELECT id,name,COALESCE(display_phone,'') phone,address FROM customers WHERE id=? AND business_id=? AND deleted_at IS NULL",
            (selected_customer_id, business_id),
        ).fetchone() if selected_customer_id else None
        params = [business_id]
        where = "WHERE o.business_id=?"
        if query:
            normalized = re.sub(r"[^0-9]", "", query).lstrip("0")
            where += " AND (o.order_no LIKE ? OR c.name LIKE ? OR c.display_phone LIKE ? OR (o.location=? AND o.status!='تم التسليم'))"
            params.extend([f"%{query}%", f"%{query}%", f"%{normalized or query}%", query.upper()])
        state = request.args.get("state")
        if state == "ready":
            where += f" AND {READY_SQL}"
        elif state == "work":
            where += f" AND o.status!='تم التسليم' AND NOT {READY_SQL}"
        state_counts = connection.execute(
            f"SELECT COALESCE(SUM({READY_SQL}),0) ready,COALESCE(SUM(o.status!='تم التسليم' AND NOT {READY_SQL}),0) work FROM orders o WHERE o.business_id=?",
            (business_id,)).fetchone()
        orders = connection.execute(
            f"""SELECT o.*,{READY_SQL} ready,c.name customer_name,COALESCE(c.display_phone,c.phone) customer_phone,
                  {LEFT_SQL}
                FROM orders o JOIN customers c ON c.id=o.customer_id
                {where} ORDER BY o.id DESC LIMIT {500 if state in ("ready", "work") else 80}""", params
        ).fetchall()
        if state == "ready":
            profile = business_profile(connection)
            orders = [{**dict(row), "whatsapp": whatsapp_ready_link(row, profile), "sent_at": message_sent_at(row)} for row in orders]
        order_summary = connection.execute(
            """SELECT COUNT(*) order_count,COALESCE(SUM(total),0) sales
               FROM orders WHERE business_id=? AND date(created_at)=?""", (business_id, selected_date)
        ).fetchone()
        received = connection.execute(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE business_id=? AND date(paid_at)=?", (business_id, selected_date)
        ).fetchone()[0]
        cash_received = connection.execute(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE business_id=? AND date(paid_at)=? AND payment_method='نقدي'",
            (business_id, selected_date),
        ).fetchone()[0]
        non_cash_received = received - cash_received
        outstanding = connection.execute(
            "SELECT COALESCE(SUM(total-paid),0) FROM orders WHERE business_id=? AND (status!='تم التسليم' OR total>paid)", (business_id,)
        ).fetchone()[0]
        summary = {"order_count": order_summary["order_count"], "sales": order_summary["sales"], "received": received, "outstanding": outstanding}
        expenses = connection.execute(
            "SELECT * FROM expenses WHERE business_id=? AND expense_date=? ORDER BY id DESC", (business_id, selected_date)
        ).fetchall()
        expense_total = sum(row["amount"] for row in expenses)
        closing = connection.execute(
            "SELECT * FROM cash_days WHERE business_id=? AND closing_date=?", (business_id, selected_date)
        ).fetchone()
        previous_closing = connection.execute(
            "SELECT actual_cash FROM cash_days WHERE business_id=? AND closing_date<? ORDER BY closing_date DESC LIMIT 1",
            (business_id, selected_date),
        ).fetchone()
        reminders = connection.execute(
            """SELECT o.id,o.order_no,o.due_date,o.status,c.name customer_name,c.phone customer_phone,
                      CAST((julianday(o.due_date)-julianday(local_now()))*24*60 AS INTEGER) minutes_left
               FROM orders o JOIN customers c ON c.id=o.customer_id
               WHERE o.business_id=? AND o.due_date IS NOT NULL AND o.status!='تم التسليم'
                 AND datetime(o.due_date) <= datetime(local_now(),'+3 hours')
               ORDER BY o.due_date LIMIT 20""", (business_id,)
        ).fetchall()
    grouped = {}
    for item in services:
        grouped.setdefault(item["category"], []).append(dict(item))
    suggested_opening_cash = previous_closing["actual_cash"] if previous_closing and previous_closing["actual_cash"] is not None else 0
    opening_cash = closing["opening_cash"] if closing else suggested_opening_cash
    cash_summary = {
        "total_received": received,
        "cash_received": cash_received,
        "non_cash_received": non_cash_received,
        "expense_total": expense_total,
        "opening_cash": opening_cash,
        "net_cash_movement": cash_received - expense_total,
        "expected_cash": opening_cash + cash_received - expense_total,
        "actual_cash": closing["actual_cash"] if closing else None,
        "difference": closing["cash_difference"] if closing else None,
    }
    return render_template(
        "dashboard.html", state=state, state_counts=state_counts, services=[dict(item) for item in services], grouped_services=grouped, orders=orders,
        summary=summary, expenses=expenses, expense_total=expense_total,
        selected_date=selected_date, query=query, closing=closing, cash_summary=cash_summary, reminders=reminders,
        selected_customer=selected_customer, auto_open_order=bool(selected_customer and request.args.get("new_order")),
    )


@app.get("/cash-accounts")
@login_required
def cash_accounts():
    business_id = current_business_id()
    try:
        if request.args.get("date_day"):
            selected_date = date(
                int(request.args.get("date_year") or 0),
                int(request.args.get("date_month") or 0),
                int(request.args.get("date_day") or 0),
            ).isoformat()
        else:
            selected_date = date.fromisoformat(request.args.get("date") or today()).isoformat()
    except (TypeError, ValueError):
        flash("أدخل تاريخًا صحيحًا بالترتيب: يوم، شهر، سنة.", "error")
        selected_date = today()
    with db() as connection:
        order_summary = connection.execute(
            """SELECT COUNT(*) order_count,COALESCE(SUM(total),0) sales
               FROM orders WHERE business_id=? AND date(created_at)=?""",
            (business_id, selected_date),
        ).fetchone()
        total_received = connection.execute(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE business_id=? AND date(paid_at)=?",
            (business_id, selected_date),
        ).fetchone()[0]
        cash_received = connection.execute(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE business_id=? AND date(paid_at)=? AND payment_method='نقدي'",
            (business_id, selected_date),
        ).fetchone()[0]
        non_cash_received = total_received - cash_received
        # LEFT JOIN: the names always add up to the totals above, whatever happened to the order later
        payments = connection.execute(
            """SELECT p.order_id,p.amount,p.payment_method,p.created_by,substr(p.paid_at,12,5) paid_time,
                      COALESCE(o.order_no,'') order_no,COALESCE(c.name,'زبون غير معروف') customer_name
               FROM payments p LEFT JOIN orders o ON o.id=p.order_id LEFT JOIN customers c ON c.id=o.customer_id
               WHERE p.business_id=? AND date(p.paid_at)=? ORDER BY p.paid_at DESC,p.id DESC""",
            (business_id, selected_date),
        ).fetchall()
        expenses = connection.execute(
            "SELECT * FROM expenses WHERE business_id=? AND expense_date=? ORDER BY id DESC",
            (business_id, selected_date),
        ).fetchall()
        expense_total = sum(row["amount"] for row in expenses)
        closing = connection.execute(
            "SELECT * FROM cash_days WHERE business_id=? AND closing_date=?",
            (business_id, selected_date),
        ).fetchone()
        previous_closing = connection.execute(
            "SELECT actual_cash FROM cash_days WHERE business_id=? AND closing_date<? ORDER BY closing_date DESC LIMIT 1",
            (business_id, selected_date),
        ).fetchone()
    suggested_opening_cash = previous_closing["actual_cash"] if previous_closing and previous_closing["actual_cash"] is not None else 0
    opening_cash = closing["opening_cash"] if closing else suggested_opening_cash
    current_expected_cash = opening_cash + cash_received - expense_total
    closing_stale = bool(closing and (
        abs(float(closing["total_received"] or 0) - float(total_received or 0)) >= 0.01
        or abs(float(closing["cash_received"] or 0) - float(cash_received or 0)) >= 0.01
        or abs(float(closing["expense_total"] or 0) - float(expense_total or 0)) >= 0.01
    ))
    cash_summary = {
        "order_count": order_summary["order_count"],
        "sales": order_summary["sales"],
        "total_received": total_received,
        "cash_received": cash_received,
        "non_cash_received": non_cash_received,
        "expense_total": expense_total,
        "opening_cash": opening_cash,
        "net_cash_movement": cash_received - expense_total,
        "expected_cash": current_expected_cash,
        "current_difference": (float(closing["actual_cash"] or 0) - current_expected_cash) if closing else None,
        "closing_stale": closing_stale,
    }
    return render_template(
        "cash_accounts.html", selected_date=selected_date, cash_summary=cash_summary,
        expenses=expenses, closing=closing, payments=payments, is_today=selected_date == today(),
        previous_day=(date.fromisoformat(selected_date) - timedelta(days=1)).isoformat(),
        next_day=(date.fromisoformat(selected_date) + timedelta(days=1)).isoformat() if selected_date < today() else None,
    )


def close_new_order(connection, business_id, order_id, subtotal, discount, paid, method):
    """Number a new order, store its totals and record what was paid with it."""
    total = max(subtotal - discount, 0)
    paid = min(paid, total)
    order_no = f"FLEX-{order_id:06d}"
    connection.execute("UPDATE orders SET order_no=?,subtotal=?,total=?,paid=? WHERE id=?", (order_no, subtotal, total, paid, order_id))
    if paid > 0:
        connection.execute(
            "INSERT INTO payments(paid_at,business_id,order_id,amount,payment_method,note,created_by) VALUES(local_now(),?,?,?,?, 'دفعة إنشاء الطلب',?)",
            (business_id, order_id, paid, method, staff_name()),
        )
    connection.execute(
        "INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'order_created',?)",
        (business_id, f"إنشاء الطلب {order_no} بقيمة {total:.2f}"),
    )
    return order_no, total


# ---- Quick order: phone number, pictures of the pieces, save. The detailed order below stays as it was.
# First match wins, so the more specific names come first. Files live in static/pieces/.
PIECE_PICTURES = (
    ("polo", "بولو"), ("gown", "سهره"), ("wedding", "عروس زفاف"), ("suit3", "ثلاث"), ("suit", "بدله"), ("dress", "فستان"),
    ("tee", "تيشيرت تيشرت"), ("blouse", "بلوزه"), ("hoodie", "هودي"), ("sweater", "كنزه سويتر جرزايه بلوفر"), ("vest", "فيست صديري"),
    ("jeans", "جينز"), ("pants", "بنطال بنطلون"), ("shorts", "شورت"), ("skirt", "تنوره"), ("jacket", "جاكيت بليزر جكيت"), ("coat", "معطف كبوت"),
    ("abaya", "عباءه عبايه جلباب"), ("thobe", "ثوب دشداشه جلابيه"), ("scarf", "وشاح شال حجاب"), ("tie", "ربطه"), ("pajama", "بيجاما"), ("shirt", "قميص"),
    ("pillow", "وساده مخده"), ("sheet", "شرشف غطاء"), ("duvet", "لحاف"), ("blanket", "بطانيه حرام"), ("towel", "منشفه بشكير"), ("tablecloth", "مفرش"),
    ("carpet", "موكيت"), ("rug", "سجاد"), ("drapes", "ثقيله"), ("curtain", "ستائر ستاره برادي"),
    ("leather", "جلدي"), ("shoe", "حذاء بوط"), ("tote", "قماشيه"), ("bag", "حقيبه شنطه"), ("basket", "كيلو"), ("iron", "كوي"),
)


def plain_arabic(text):
    """Spelling differences that people do not notice while typing: أ/ا, ة/ه, ى/ي."""
    text = re.sub("[ً-ْـ]", "", text or "")
    return re.sub(r"\s+", " ", re.sub("[أإآ]", "ا", text).replace("ة", "ه").replace("ى", "ي")).strip()


def piece_picture(name):
    plain = plain_arabic(name)
    if "حقيبه قماش" in plain:
        return "tote"
    return next((picture for picture, words in PIECE_PICTURES if any(word in plain for word in words.split())), "cover")


def quick_pieces(connection, business_id):
    """The laundry's own price list grouped by piece, the most used pieces first."""
    used = dict(connection.execute(
        """SELECT i.service_id,COUNT(*) FROM order_items i JOIN orders o ON o.id=i.order_id
           WHERE o.business_id=? AND i.service_id IS NOT NULL AND date(o.created_at)>=date(local_now(),'-120 days') GROUP BY i.service_id""",
        (business_id,)).fetchall())
    if sum(used.values()) < 30:  # too early to know; pictures must not jump around after every order
        used = {}
    usual = ("shirt", "pants", "suit", "tee", "jeans", "jacket", "dress", "abaya", "sweater")
    pieces = {}
    for row in connection.execute("SELECT * FROM services WHERE business_id=? AND active=1 ORDER BY sort_order,id", (business_id,)):
        piece = pieces.setdefault((row["category"], row["name"]), {"name": row["name"], "img": piece_picture(row["name"]), "options": [], "used": 0})
        plain = row["treatment"] in ("", "حسب الوصف")
        piece["options"].append({"id": row["id"], "price": row["price"], "unit": row["unit"],
                                 "label": ("العدد" if row["unit"] == "قطعة" else "الكمية") if plain else row["treatment"]})
        piece["used"] += used.get(row["id"], 0)
    first = {}
    for piece in pieces.values():
        first.setdefault(piece["img"], piece["name"])
    order = {name: index for index, (picture, name) in enumerate((p, first[p]) for p in usual if p in first)}
    return sorted(pieces.values(), key=lambda piece: (-piece["used"], order.get(piece["name"], 99)))


@app.get("/quick")
@login_required
def quick_order():
    business_id = current_business_id()
    with db() as connection:
        pieces = quick_pieces(connection, business_id)
        customers = connection.execute(
            """SELECT c.id,c.name,COALESCE(c.display_phone,'') phone,MAX(o.created_at) last_at
               FROM customers c LEFT JOIN orders o ON o.customer_id=c.id
               WHERE c.business_id=? AND c.deleted_at IS NULL GROUP BY c.id ORDER BY last_at DESC,c.id DESC LIMIT 5000""",
            (business_id,)).fetchall()
        # opened from a customer's own page: that customer is already chosen
        chosen = request.args.get("customer", type=int)
        if chosen and not any(c["id"] == chosen for c in customers):
            customers += connection.execute("SELECT id,name,COALESCE(display_phone,'') phone,NULL last_at FROM customers WHERE id=? AND business_id=? AND deleted_at IS NULL",
                                            (chosen, business_id)).fetchall()
        currency = business_profile(connection)["currency"]
    return render_template("quick.html", pieces=pieces, customers=[[c["id"], c["name"], c["phone"], (c["last_at"] or "")[:10]] for c in customers],
                           default_prefix=CURRENCY_PHONE_PREFIX.get(currency, "970"), today_iso=today())


def quick_customer(connection, business_id, data):
    """The customer of a quick order: a chosen one, one already saved with this number, or a new file."""
    chosen = data.get("id")
    if chosen:
        return connection.execute("SELECT id,name,COALESCE(display_phone,'') phone FROM customers WHERE id=? AND business_id=? AND deleted_at IS NULL",
                                  (chosen, business_id)).fetchone()
    name = " ".join(str(data.get("name") or "").split())[:120]
    typed = re.sub(r"\D", "", str(data.get("phone") or ""))
    prefix = data.get("prefix")
    # typed with its country code (00970599…, +970599…)
    code = next((code for code, _ in PHONE_PREFIXES if typed.lstrip("0").startswith(code) and len(typed.lstrip("0")) >= len(code) + 8), None)
    if code:
        prefix, typed = code, typed.lstrip("0")[len(code):]
    if not name:
        raise ValueError("اكتب اسم الزبون.")
    phone = ""
    key = f"{business_id}:none:{secrets.token_hex(8)}"
    if typed:
        phone, local = normalized_phone(prefix, typed)
        if not 8 <= len(local) <= 11:
            raise ValueError("رقم الهاتف غير مكتمل.")
        key = f"{business_id}:{phone}"
        known = connection.execute("SELECT id,deleted_at FROM customers WHERE business_id=? AND phone=?", (business_id, key)).fetchone()
        if known:
            if known["deleted_at"]:
                connection.execute("UPDATE customers SET deleted_at=NULL,name=? WHERE id=?", (name, known["id"]))
            return connection.execute("SELECT id,name,COALESCE(display_phone,'') phone FROM customers WHERE id=?", (known["id"],)).fetchone()
    new_id = connection.execute(
        "INSERT INTO customers(created_at,business_id,name,phone,display_phone,address) VALUES(local_now(),?,?,?,?,'')",
        (business_id, name, key, phone)).lastrowid
    return {"id": new_id, "name": name, "phone": phone}


@app.post("/quick")
@login_required
def save_quick_order():
    business_id = current_business_id()
    data = request.get_json(silent=True) or {}
    token = str(data.get("token") or "")[:64]
    try:
        wanted = [(int(line["id"]), float(line["quantity"]), str(line.get("note") or "").strip()[:200]) for line in data.get("lines") or []]
        paid = float(data.get("paid") or 0)
        due = datetime.strptime(str(data.get("due")), "%Y-%m-%d").strftime("%Y-%m-%d")
        due += "T23:00" if due == today() and local_now().hour >= 17 else "T18:00"
        if not all(math.isfinite(value) for value in [paid, *(line[1] for line in wanted)]):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return jsonify(error="تحقق من الموعد والمبلغ والكميات."), 400
    method = data.get("method") if data.get("method") in ("نقدي", "بطاقة") else "نقدي"
    try:
        with db() as connection:
            connection.execute("BEGIN IMMEDIATE")
            # the same tap sent twice (weak internet) must not become two orders
            saved = token and connection.execute(
                """SELECT o.id,o.order_no,o.total,c.id customer_id,c.name,COALESCE(c.display_phone,'') phone FROM orders o
                   JOIN customers c ON c.id=o.customer_id WHERE o.business_id=? AND o.quick_token=?""", (business_id, token)).fetchone()
            if saved:
                return jsonify(id=saved["id"], order_no=saved["order_no"], total=saved["total"], url=url_for("order_detail", order_id=saved["id"]),
                               invoice=whatsapp_invoice_link(connection, saved["id"]), pdf=url_for("invoice_file", order_id=saved["id"]),
                               customer={"id": saved["customer_id"], "name": saved["name"], "phone": saved["phone"]})
            lines = []
            for service_id, quantity, note in wanted:
                service = connection.execute("SELECT * FROM services WHERE id=? AND business_id=? AND active=1", (service_id, business_id)).fetchone()
                if not service:
                    raise ValueError("تغيّرت قائمة الأسعار. حدّث الصفحة ثم أعد المحاولة.")
                quantity = float(int(round(quantity))) if service["unit"] == "قطعة" else round(quantity, 3)
                if quantity > 0:
                    lines.append((service, quantity, note))
            if not lines:
                raise ValueError("اختر قطعة واحدة على الأقل.")
            customer = quick_customer(connection, business_id, data.get("customer") or {})
            if not customer:
                raise ValueError("ملف الزبون غير موجود.")
            order_id = connection.execute(
                """INSERT INTO orders(created_at,business_id,customer_id,due_date,discount,paid,payment_method,notes,created_by,quick_token)
                   VALUES(local_now(),?,?,?,0,0,?,?,?,?)""",
                (business_id, customer["id"], due, method, str(data.get("notes") or "").strip()[:1000], staff_name(), token or None)).lastrowid
            subtotal = 0
            for service, quantity, note in lines:
                name = service["name"] if service["treatment"] == "حسب الوصف" else f"{service['name']} — {service['treatment']}"
                line_total = quantity * service["price"]
                subtotal += line_total
                connection.execute(
                    """INSERT INTO order_items(order_id,service_id,service_name,quantity,unit,unit_price,line_total,item_note)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (order_id, service["id"], name, quantity, service["unit"], service["price"], line_total, note))
            order_no, total = close_new_order(connection, business_id, order_id, subtotal, 0, max(paid, 0), method)
            customer = {"id": customer["id"], "name": customer["name"], "phone": customer["phone"]}
            invoice = whatsapp_invoice_link(connection, order_id)
    except ValueError as problem:
        return jsonify(error=str(problem)), 400
    return jsonify(id=order_id, order_no=order_no, total=total, url=url_for("order_detail", order_id=order_id), customer=customer, invoice=invoice, pdf=url_for("invoice_file", order_id=order_id))


@app.post("/customers/<int:customer_id>/phone")
@login_required
def add_customer_phone(customer_id):
    """A customer taken in without a number can get one later, so the WhatsApp messages work."""
    business_id = current_business_id()
    phone, local = normalized_phone(request.form.get("phone_prefix"), request.form.get("phone", ""))
    with db() as connection:
        customer = connection.execute(
            "SELECT id FROM customers WHERE id=? AND business_id=? AND deleted_at IS NULL AND COALESCE(display_phone,'')=''", (customer_id, business_id)).fetchone()
        if not customer:
            return message_page("الزبون غير موجود"), 404
        if not 8 <= len(local) <= 11:
            flash("رقم الهاتف غير مكتمل.", "error")
        elif connection.execute("SELECT 1 FROM customers WHERE phone=?", (f"{business_id}:{phone}",)).fetchone():
            flash("رقم الهاتف مسجل لزبون سابق.", "error")
        else:
            connection.execute("UPDATE customers SET phone=?,display_phone=? WHERE id=?", (f"{business_id}:{phone}", phone, customer_id))
            flash("تم حفظ رقم الهاتف.", "success")
    return redirect(url_for("customer_detail", customer_id=customer_id))


@app.post("/orders")
@login_required
def create_order():
    business_id = current_business_id()
    name = request.form.get("customer_name", "").strip()
    phone = re.sub(r"[^0-9+]", "", request.form.get("customer_phone", ""))
    item_types = request.form.getlist("item_type[]")
    service_ids = request.form.getlist("service_id[]")
    manual_names = request.form.getlist("manual_name[]")
    item_units = request.form.getlist("item_unit[]")
    item_treatments = request.form.getlist("item_treatment[]")
    item_prices = request.form.getlist("item_price[]")
    quantities = request.form.getlist("quantity[]")
    item_notes = request.form.getlist("item_note[]")
    save_manual = request.form.getlist("save_manual[]")
    selected_customer_id = request.form.get("customer_id", type=int)
    if not selected_customer_id:
        flash("اختر زبوناً مسجلاً قبل إنشاء الطلب.", "error")
        return redirect(url_for("dashboard"))
    if not name or not phone or not item_types:
        flash("أدخل بيانات الزبون وأضف خدمة واحدة على الأقل.", "error")
        return redirect(url_for("dashboard"))
    try:
        due_date = requested_due_date()
        discount = form_number("discount")
        paid = form_number("paid")
        if discount is None or paid is None:
            raise ValueError
        discount, paid = max(discount, 0), max(paid, 0)
        for raw in quantities + item_prices:
            if form_number("", source=raw) is None:
                raise ValueError
    except (TypeError, ValueError, IndexError):
        flash("تحقق من التاريخ والمبالغ والكميات قبل حفظ الطلب.", "error")
        return redirect(url_for("dashboard", customer=selected_customer_id, new_order=1))
    with db() as connection:
        customer_key = f"{business_id}:{phone}"
        customer = connection.execute(
            "SELECT id,name,COALESCE(display_phone,'') phone FROM customers WHERE business_id=? AND id=? AND deleted_at IS NULL",
            (business_id, selected_customer_id),
        ).fetchone()
        if not customer:
            flash("ملف الزبون غير موجود.", "error")
            return redirect(url_for("dashboard"))
        customer_id = customer["id"]
        name, phone = customer["name"], customer["phone"]
        order_id = connection.execute(
            """INSERT INTO orders(created_at,business_id,customer_id,due_date,discount,paid,payment_method,notes,created_by)
               VALUES(local_now(),?,?,?,?,?,?,?,?)""",
            (business_id, customer_id, due_date, discount, paid,
             request.form.get("payment_method", "نقدي"), request.form.get("notes", "").strip(), staff_name()),
        ).lastrowid
        subtotal = 0
        for index, item_type in enumerate(item_types):
            quantity = max(form_number("", 1, source=quantities[index] if index < len(quantities) else "") or 1, 0.01)
            if item_type == "manual":
                service_name = (manual_names[index] if index < len(manual_names) else "").strip()
                unit = (item_units[index] if index < len(item_units) else "قطعة").strip() or "قطعة"
                treatment = (item_treatments[index] if index < len(item_treatments) else "حسب الوصف").strip() or "حسب الوصف"
                unit_price = max(form_number("", 0, source=item_prices[index] if index < len(item_prices) else "") or 0, 0)
                service_id = None
                if not service_name:
                    continue
                if index < len(save_manual) and save_manual[index] == "1":
                    existing = connection.execute(
                        "SELECT id FROM services WHERE business_id=? AND name=? AND treatment=? AND unit=?",
                        (business_id, service_name, treatment, unit),
                    ).fetchone()
                    if existing:
                        service_id = existing["id"]
                    else:
                        service_id = connection.execute(
                            "INSERT INTO services(business_id,category,name,treatment,unit,price) VALUES(?,?,?,?,?,?)",
                            (business_id, "خدمات خاصة", service_name, treatment, unit, unit_price),
                        ).lastrowid
            else:
                raw_service_id = service_ids[index] if index < len(service_ids) else ""
                service = connection.execute(
                    "SELECT * FROM services WHERE id=? AND business_id=? AND active=1",
                    (raw_service_id, business_id),
                ).fetchone()
                if not service:
                    continue
                service_id = service["id"]
                service_name = service["name"]
                treatment = service["treatment"]
                unit = service["unit"]
                unit_price = service["price"]
            if unit == "قطعة":
                quantity = float(max(int(round(quantity)), 1))
            stored_service_name = service_name if treatment == "حسب الوصف" else f"{service_name} — {treatment}"
            line_total = quantity * unit_price
            item_note = (item_notes[index] if index < len(item_notes) else "").strip()
            subtotal += line_total
            connection.execute(
                """INSERT INTO order_items(order_id,service_id,service_name,quantity,unit,unit_price,line_total,item_note)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (order_id, service_id, stored_service_name, quantity, unit, unit_price, line_total, item_note),
            )
        order_no, _ = close_new_order(connection, business_id, order_id, subtotal, discount, paid,
                                      request.form.get("payment_method", "نقدي"))
    flash(f"تم حفظ الطلب {order_no} بنجاح.", "success")
    return redirect(url_for("order_detail", order_id=order_id))


@app.get("/api/customers")
@login_required
def customer_lookup():
    business_id = current_business_id()
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify(customers=[])
    term = f"%{query}%"
    digits = re.sub(r"[^0-9]", "", query).lstrip("0")
    phone_term = f"%{digits}%" if digits else term
    with db() as connection:
        customers = connection.execute(
            """SELECT c.id,c.name,COALESCE(c.display_phone,'') phone,COALESCE(c.address,'') address,
                      COUNT(o.id) order_count,
                      SUM(CASE WHEN o.id IS NOT NULL AND o.status!='تم التسليم' THEN 1 ELSE 0 END) open_count,
                      MAX(o.created_at) last_order_at
               FROM customers c LEFT JOIN orders o ON o.customer_id=c.id AND o.business_id=c.business_id
               WHERE c.business_id=? AND c.deleted_at IS NULL AND (c.name LIKE ? OR COALESCE(c.display_phone,'') LIKE ?)
               GROUP BY c.id,c.name,c.display_phone
               ORDER BY open_count DESC,last_order_at DESC LIMIT 10""",
            (business_id, term, phone_term),
        ).fetchall()
        result = []
        for customer in customers:
            open_orders = connection.execute(
                """SELECT id,order_no,status,due_date,total,paid,ready_at,location FROM orders
                   WHERE business_id=? AND customer_id=? AND status!='تم التسليم'
                   ORDER BY id DESC LIMIT 5""",
                (business_id, customer["id"]),
            ).fetchall()
            result.append({
                "id": customer["id"], "name": customer["name"], "phone": customer["phone"], "address": customer["address"],
                "order_count": customer["order_count"], "open_count": customer["open_count"] or 0,
                "orders": [{**dict(order), "ready": is_ready(order)} for order in open_orders],
            })
    return jsonify(customers=result)


@app.get("/customers")
@login_required
def customers():
    with db() as connection:
        rows = connection.execute(
            """SELECT c.id,c.name,COALESCE(c.display_phone,'') phone,COALESCE(c.address,'') address,
                      COUNT(o.id) order_count,MAX(o.created_at) last_order_at
               FROM customers c LEFT JOIN orders o ON o.customer_id=c.id AND o.business_id=c.business_id
               WHERE c.business_id=? AND c.deleted_at IS NULL GROUP BY c.id ORDER BY c.name""",
            (current_business_id(),),
        ).fetchall()
    return render_template("customers.html", customers=rows)


@app.post("/customers")
@login_required
def create_customer():
    name = " ".join(request.form.get("name", "").split())
    prefix = request.form.get("phone_prefix", "00970")
    address = request.form.get("address", "").strip()
    phone, local_phone = normalized_phone(prefix, request.form.get("phone", ""))
    if len(name.split()) < 2 or len(local_phone) < 8 or not address:
        flash("أدخل اسم الزبون واسم عائلته ورقم هاتف صحيح وعنوان السكن.", "error")
        return redirect(url_for("customers"))
    business_id = current_business_id()
    customer_key = f"{business_id}:{phone}"
    with db() as connection:
        known = connection.execute("SELECT id,deleted_at FROM customers WHERE business_id=? AND phone=?", (business_id, customer_key)).fetchone()
        if known and known["deleted_at"]:
            connection.execute("UPDATE customers SET deleted_at=NULL,name=?,address=? WHERE id=?", (name, address, known["id"]))
            flash("هذا الزبون كان محذوفاً، وتمت استعادة ملفه مع طلباته القديمة.", "success")
            return redirect(url_for("customer_detail", customer_id=known["id"]))
        if known:
            flash("رقم الهاتف مسجل لزبون سابق.", "error")
            return redirect(url_for("customers"))
        customer_id = connection.execute(
            "INSERT INTO customers(created_at,business_id,name,phone,display_phone,address) VALUES(local_now(),?,?,?,?,?)",
            (business_id, name, customer_key, phone, address),
        ).lastrowid
    flash("تم إنشاء ملف الزبون. يمكنك الآن إضافة طلب له.", "success")
    return redirect(url_for("customer_detail", customer_id=customer_id))


@app.get("/customers/<int:customer_id>")
@login_required
def customer_detail(customer_id):
    with db() as connection:
        customer = connection.execute(
            "SELECT id,name,COALESCE(display_phone,'') phone,COALESCE(address,'') address FROM customers WHERE id=? AND business_id=? AND deleted_at IS NULL",
            (customer_id, current_business_id()),
        ).fetchone()
        if not customer:
            return message_page("الزبون غير موجود"), 404
        orders = connection.execute(
            "SELECT * FROM orders WHERE customer_id=? AND business_id=? ORDER BY id DESC",
            (customer_id, current_business_id()),
        ).fetchall()
    debt = sum(max(order["total"] - order["paid"], 0) for order in orders)
    return render_template("customer.html", customer=customer, orders=orders, debt=debt if debt > 0.001 else 0)


@app.post("/customers/<int:customer_id>/delete")
@login_required
def delete_customer(customer_id):
    """Remove a customer from the directory. With past orders the file is only hidden, so invoices and accounts stay right."""
    business_id = current_business_id()
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        customer = connection.execute(
            "SELECT id,name FROM customers WHERE id=? AND business_id=? AND deleted_at IS NULL", (customer_id, business_id)).fetchone()
        if not customer:
            return message_page("الزبون غير موجود"), 404
        total, waiting = connection.execute(
            "SELECT COUNT(*),COALESCE(SUM(status!='تم التسليم'),0) FROM orders WHERE customer_id=?", (customer_id,)).fetchone()
        if waiting:
            flash(f"لا يمكن حذف {customer['name']} الآن: لديه {waiting} طلب لم يُسلَّم بعد. سلّم الطلبات أولاً ثم احذفه.", "error")
            return redirect(url_for("customer_detail", customer_id=customer_id))
        if total:
            connection.execute("UPDATE customers SET deleted_at=local_now() WHERE id=?", (customer_id,))
        else:
            connection.execute("DELETE FROM customers WHERE id=?", (customer_id,))
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'customer_deleted',?)",
                           (business_id, f"حذف الزبون {customer['name']}"))
    flash(f"تم حذف {customer['name']} من قائمة الزبائن." + (" طلباته القديمة محفوظة في الحسابات." if total else ""), "success")
    return redirect(url_for("customers"))


# WhatsApp messages to customers never carry prices, amounts, order numbers or any hint of money, by the product owner's decision.
# The one exception is the invoice itself, sent only when the laundry taps "send the invoice" (whatsapp_invoice_link).
def customer_whatsapp(phone, text):
    from urllib.parse import quote
    digits = re.sub(r"\D", "", phone or "")
    return f"https://wa.me/{digits}?text={quote(text.rstrip(' ') + ('' if text.endswith(chr(10)) else ' ') + 'أهلا وسهلا.')}" if len(digits) >= 8 else ""


def whatsapp_invoice_link(connection, order_id):
    """The whole invoice as a message to its customer; empty when the customer has no number."""
    order = connection.execute(
        """SELECT o.*,c.name customer_name,COALESCE(c.display_phone,c.phone) customer_phone
           FROM orders o JOIN customers c ON c.id=o.customer_id WHERE o.id=?""", (order_id,)).fetchone()
    profile = business_profile(connection)
    symbol = profile["currency_symbol"]
    text = [f"مرحبا {order['customer_name'].split()[0]}، هاي فاتورتك من {profile['business_name']}.", "",
            f"رقم الطلب: {order['order_no']}", f"التاريخ: {date_dmy(order['created_at'])}", ""]
    for item in connection.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order_id,)):
        amount = f"العدد {qty(item['quantity'])}" if item["unit"] == "قطعة" else f"{qty(item['quantity'])} {item['unit']}"
        text.append(f"{item['service_name'].replace(' — ', '، ')}: {amount}، السعر {money(item['line_total'])} {symbol}"
                    + (f" (ملاحظة: {item['item_note']})" if item["item_note"] else ""))
    text.append("")
    if order["discount"]:
        text.append(f"الخصم: {money(order['discount'])} {symbol}")
    text.append(f"الإجمالي: {money(order['total'])} {symbol}")
    if order["paid"]:
        text += [f"المدفوع: {money(order['paid'])} {symbol}", f"المتبقي: {money(order['total'] - order['paid'])} {symbol}"]
    if order["due_date"] and order["status"] != "تم التسليم":
        text.append(f"موعد التسليم: {date_dmy(order['due_date'])}")
    if profile["invoice_note"]:
        text += ["", profile["invoice_note"].strip()]
    return customer_whatsapp(order["customer_phone"], "\n".join(text) + "\n\n")


@app.get("/orders/<int:order_id>/invoice.pdf")
@login_required
def invoice_file(order_id):
    """The invoice to share from the phone's own share menu, WhatsApp included."""
    from flex_dryclean.invoice import invoice_pdf
    with db() as connection:
        order = connection.execute("SELECT o.*,c.name customer_name FROM orders o JOIN customers c ON c.id=o.customer_id WHERE o.id=? AND o.business_id=?",
                                   (order_id, current_business_id())).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        items = connection.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order_id,)).fetchall()
        profile = business_profile(connection)
        currency = connection.execute("SELECT currency FROM businesses WHERE id=?", (current_business_id(),)).fetchone()["currency"]
        logo = connection.execute("SELECT image FROM business_logos WHERE business_id=?", (current_business_id(),)).fetchone()
    totals = [("المجموع قبل الخصم", money(order["total"] + order["discount"]), False), ("الخصم", money(order["discount"]), False)] if order["discount"] else []
    totals.append(("الإجمالي", money(order["total"]), True))
    totals += [("المدفوع", money(order["paid"]), False), ("المتبقي", money(order["total"] - order["paid"]), False)]
    pdf = invoice_pdf({
        "logo": logo["image"] if logo else None, "business": profile["business_name"], "phone": profile["business_phone"],
        "address": profile["business_address"], "customer": order["customer_name"], "order_no": order["order_no"],
        "date": date_dmy(order["created_at"]), "due": date_dmy(order["due_date"]) if order["due_date"] else "",
        "items": [{"name": item["service_name"].replace(" — ", "، "), "note": item["item_note"],
                   "quantity": qty(item["quantity"]) if item["unit"] == "قطعة" else f"{qty(item['quantity'])} {item['unit']}",
                   "price": money(item["unit_price"]), "total": money(item["line_total"])} for item in items],
        # the font has no shekel sign, so the word is written
        "totals": totals, "currency": "شيقل" if currency == "ILS" else profile["currency_symbol"], "note": profile["invoice_note"].strip()})
    return Response(pdf, mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="{order["order_no"]}.pdf"', "Cache-Control": "no-store"})


def ready_pieces(count):
    """How many pieces wait for the customer, in correct Arabic."""
    if count == 1:
        return "قطعة وحدة جاهزة"
    if count == 2:
        return "قطعتين جاهزات"
    return f"{qty(count)} {'قطع' if 3 <= count <= 10 else 'قطعة'} جاهزات"


def whatsapp_debt_link(debtor, profile):
    return customer_whatsapp(debtor["phone"], f"مرحبا {debtor['name'].split()[0]}، معك {profile['business_name']}. "
                                              "منستناك تمرّ علينا وقت ما بيناسبك.")


@app.get("/debts")
@login_required
def debts():
    """Who still owes money. By default only for pieces already handed over; ?all=1 adds orders still in the shop."""
    show_all = request.args.get("all") == "1"
    with db() as connection:
        profile = business_profile(connection)
        rows = connection.execute(
            """SELECT o.id,o.order_no,o.status,o.created_at,o.total-o.paid AS left_amount,
                      o.status='تم التسليم' OR EXISTS(SELECT 1 FROM order_items i WHERE i.order_id=o.id AND i.delivered_qty>0.0005) taken,
                      c.id customer_id,c.name,COALESCE(c.display_phone,'') phone,c.deleted_at
               FROM orders o JOIN customers c ON c.id=o.customer_id
               WHERE o.business_id=? AND o.total-o.paid>0.001 ORDER BY o.id""",
            (current_business_id(),),
        ).fetchall()
    taken = [row for row in rows if row["taken"]]
    debtors = {}
    for row in rows if show_all else taken:
        debtor = debtors.setdefault(row["customer_id"], {
            "id": row["customer_id"], "name": row["name"], "phone": row["phone"],
            "deleted": bool(row["deleted_at"]), "total": 0, "orders": []})
        debtor["total"] += row["left_amount"]
        debtor["orders"].append({"id": row["id"], "order_no": row["order_no"], "status": row["status"],
                                 "created_at": row["created_at"], "left": row["left_amount"]})
    for debtor in debtors.values():
        debtor["whatsapp"] = whatsapp_debt_link(debtor, profile)
    return render_template("debts.html", debtors=sorted(debtors.values(), key=lambda d: -d["total"]), show_all=show_all,
                           taken_total=sum(row["left_amount"] for row in taken), all_total=sum(row["left_amount"] for row in rows))


@app.get("/orders/<int:order_id>")
@login_required
def order_detail(order_id):
    with db() as connection:
        order = connection.execute(
            """SELECT o.*,c.name customer_name,COALESCE(c.display_phone,c.phone) customer_phone
               FROM orders o JOIN customers c ON c.id=o.customer_id WHERE o.id=? AND o.business_id=?""", (order_id, current_business_id())
        ).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        items = connection.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order_id,)).fetchall()
        history = connection.execute("SELECT * FROM order_deliveries WHERE order_id=? ORDER BY batch DESC,id", (order_id,)).fetchall()
        payments = connection.execute("SELECT amount,paid_at,payment_method,created_by FROM payments WHERE order_id=? ORDER BY id", (order_id,)).fetchall()
        profile = business_profile(connection)
        invoice_link = whatsapp_invoice_link(connection, order_id)
        locations = recent_locations(connection, current_business_id())
    by_staff = bool(order["created_by"]) or any(payment["created_by"] for payment in payments)
    ready = is_ready(order)
    batches = []
    for row in history:
        if not batches or batches[-1]["batch"] != row["batch"]:
            batches.append({"batch": row["batch"], "delivered_at": row["delivered_at"], "lines": []})
        batches[-1]["lines"].append(row)
    remaining = remaining_items(items)
    delivered_total = sum(item["delivered_qty"] for item in items)
    partly = delivered_total > QTY_EPS and bool(remaining)
    left_pieces = sum(left for _, left in remaining) if all(item["unit"] == "قطعة" for item, _ in remaining) else None
    return render_template("order.html", order={**dict(order), "sent_at": message_sent_at(order)}, items=items, batches=batches, remaining=remaining, partly=partly,
                           delivered_total=qty(delivered_total), payments=payments if by_staff and not staff_name() else [],
                           show_recorder=by_staff and not staff_name(),
                           ready=ready, locations=locations, invoice_link=invoice_link,
                           whatsapp=whatsapp_ready_link({**dict(order), "left_text": partly, "left_pieces": left_pieces}, profile) if ready else "")


def label_options(source):
    """Sticker choices from a request, always safe to print."""
    from flex_dryclean import labels

    def number(name, default, low, high):
        try:
            value = float(source.get(name) or default)
        except ValueError:
            return default
        return max(low, min(value, high)) if value == value else default
    sheet = source.get("sheet") if source.get("sheet") in labels.SHEETS else "64"
    return {"kind": "roll" if source.get("kind") == "roll" else "a4", "sheet": sheet,
            "width": number("width", 50, *labels.ROLL_WIDTH), "height": number("height", 20, *labels.ROLL_HEIGHT),
            "start": int(number("start", 1, 1, labels.per_sheet(sheet))), "count": int(number("count", 1, 1, labels.MAX_LABELS))}


def label_order(connection, order_id):
    return connection.execute(
        "SELECT o.id,o.order_no,c.name FROM orders o JOIN customers c ON c.id=o.customer_id WHERE o.id=? AND o.business_id=?",
        (order_id, current_business_id())).fetchone()


@app.get("/orders/<int:order_id>/labels")
@login_required
def order_labels(order_id):
    from flex_dryclean import labels
    with db() as connection:
        order = label_order(connection, order_id)
        if not order:
            return message_page("الطلب غير موجود"), 404
        items = connection.execute("SELECT service_name,unit,quantity FROM order_items WHERE order_id=? ORDER BY id", (order_id,)).fetchall()
        saved = connection.execute("SELECT label_kind,label_sheet,label_width,label_height,label_next FROM businesses WHERE id=?", (current_business_id(),)).fetchone()
    # One sticker per piece; what is weighed or measured gets one, and the owner sets the right number.
    pieces = sum(int(item["quantity"]) if item["unit"] == "قطعة" else 1 for item in items)
    sheets = {key: {"cols": s["cols"], "rows": s["rows"], "w": s["w"], "h": s["h"]} for key, s in labels.SHEETS.items()}
    return render_template("labels.html", order=order, count=max(1, min(pieces, labels.MAX_LABELS)), sheets=sheets, first_time=not saved["label_kind"],
                           measured=any(item["unit"] != "قطعة" for item in items), max_labels=labels.MAX_LABELS,
                           setup={"kind": saved["label_kind"] or "a4", "sheet": saved["label_sheet"] if saved["label_sheet"] in sheets else "64",
                                  "width": saved["label_width"] or 50, "height": saved["label_height"] or 20, "start": saved["label_next"] or 1})


@app.get("/orders/<int:order_id>/labels/preview")
@login_required
def labels_preview(order_id):
    from flex_dryclean import labels
    with db() as connection:
        order = label_order(connection, order_id)
    if not order:
        return jsonify({}), 404
    options = label_options(request.args)
    return jsonify(labels.preview(order["name"], options["kind"], options["sheet"], options["width"], options["height"]))


@app.get("/orders/<int:order_id>/labels.pdf")
@login_required
def labels_file(order_id):
    from flex_dryclean import labels
    with db() as connection:
        order = label_order(connection, order_id)
    if not order:
        return message_page("الطلب غير موجود"), 404
    options = label_options(request.args)
    pdf = labels.labels_pdf(order["name"], options["count"], options["kind"], options["sheet"], options["width"], options["height"], options["start"])
    return Response(pdf, mimetype="application/pdf", headers={"Content-Disposition": f'inline; filename="stickers-{order_id}.pdf"', "Cache-Control": "no-store"})


@app.post("/labels/setup")
@login_required
def save_label_setup():
    """Remember the choice. printed=1 also moves on to the first unused sticker of the A4 sheet."""
    from flex_dryclean import labels
    options = label_options(request.form)
    start = options["start"]
    if request.form.get("printed") == "1" and options["kind"] == "a4":
        start = (start - 1 + options["count"]) % labels.per_sheet(options["sheet"]) + 1
    with db() as connection:
        connection.execute("UPDATE businesses SET label_kind=?,label_sheet=?,label_width=?,label_height=?,label_next=? WHERE id=?",
                           (options["kind"], options["sheet"], options["width"], options["height"], start, current_business_id()))
    return jsonify({"next": start})


QTY_EPS = 0.0005
PARTIAL_STATUS = "تسليم جزئي"


def remaining_items(items):
    """Lines that still have something in the shop: (item, quantity left)."""
    return [(item, item["quantity"] - item["delivered_qty"]) for item in items
            if item["quantity"] - item["delivered_qty"] > QTY_EPS]


def hand_over(connection, business_id, order_id, lines):
    """Record one handover of [(item, quantity)]; everything gone closes the order."""
    stamp = local_stamp()
    batch = connection.execute("SELECT COALESCE(MAX(batch),0)+1 FROM order_deliveries WHERE order_id=?", (order_id,)).fetchone()[0]
    for item, quantity in lines:
        connection.execute("UPDATE order_items SET delivered_qty=MIN(quantity,ROUND(delivered_qty+?,3)) WHERE id=?", (quantity, item["id"]))
        connection.execute(
            """INSERT INTO order_deliveries(business_id,order_id,batch,order_item_id,service_name,unit,quantity,delivered_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (business_id, order_id, batch, item["id"], item["service_name"], item["unit"], quantity, stamp))
    left = remaining_items(connection.execute("SELECT * FROM order_items WHERE order_id=?", (order_id,)).fetchall())
    if left:
        connection.execute(
            "UPDATE orders SET ready_at=CASE WHEN status='جاهز' THEN COALESCE(ready_at,?) ELSE ready_at END,status=?,delivered_at=NULL WHERE id=?",
            (stamp, PARTIAL_STATUS, order_id))
    else:
        connection.execute("UPDATE orders SET status='تم التسليم',delivered_at=? WHERE id=?", (stamp, order_id))
    return left


def undo_last_batch(connection, order_id):
    """Take back the latest handover. False when there is none, or its pieces already came back."""
    rows = connection.execute(
        """SELECT d.*,i.delivered_qty FROM order_deliveries d LEFT JOIN order_items i ON i.id=d.order_item_id AND i.order_id=d.order_id
           WHERE d.order_id=? AND d.batch=(SELECT MAX(batch) FROM order_deliveries WHERE order_id=?)""", (order_id, order_id)).fetchall()
    if not rows or any(row["delivered_qty"] is None or row["delivered_qty"] + QTY_EPS < row["quantity"] for row in rows):
        return False
    for row in rows:
        connection.execute("UPDATE order_items SET delivered_qty=MAX(0,ROUND(delivered_qty-?,3)) WHERE id=?", (row["quantity"], row["order_item_id"]))
    connection.execute("DELETE FROM order_deliveries WHERE order_id=? AND batch=?", (order_id, rows[0]["batch"]))
    return True


def whatsapp_partial_link(order, pieces, profile):
    """pieces = how many are left, or None when something is measured by weight or size."""
    left = ready_pieces(pieces) if pieces else "باقي الطلب جاهز"
    return customer_whatsapp(order["customer_phone"], f"مرحبا {order['customer_name'].split()[0]}، استلمت جزء من طلبك، "
                                                      f"{'وباقي إلك ' + left if pieces else 'و' + left} للاستلام من {profile['business_name']}.")


@app.post("/orders/<int:order_id>/deliver")
@login_required
def deliver_items(order_id):
    business_id = current_business_id()
    back = redirect(url_for("order_detail", order_id=order_id))
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        order = connection.execute("SELECT * FROM orders WHERE id=? AND business_id=?", (order_id, business_id)).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        items = connection.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order_id,)).fetchall()
        # A double click or a stale page must not hand the same pieces over twice.
        if request.form.get("seen_delivered") != qty(sum(item["delivered_qty"] for item in items)):
            flash("تغيّر الطلب منذ فتح الصفحة. راجع القطع المتبقية وحاول مرة أخرى.", "error")
            return back
        lines = []
        for item, left in remaining_items(items):
            # One ticked box per piece (a single box for a weight or a length); no box ticked means nothing handed over.
            ticked = [form_number("", None, source=value) for value in request.form.getlist(f"deliver_{item['id']}")]
            amount = None if any(value is None or value < 0 for value in ticked) else sum(ticked)
            if amount is None or amount < 0 or amount > left + QTY_EPS or (item["unit"] == "قطعة" and amount != int(amount)):
                flash(f"الكمية غير صحيحة في «{item['service_name']}». الباقي {qty(left)} {item['unit']}.", "error")
                return back
            amount = round(min(amount, left), 3)
            if amount > 0:
                lines.append((item, amount))
        if not lines:
            flash("حدّد قطعة واحدة على الأقل استلمها الزبون.", "error")
            return back
        left = hand_over(connection, business_id, order_id, lines)
        listing = "، ".join(f"{qty(amount)} {item['unit']} {item['service_name']}" for item, amount in lines)
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'items_delivered',?)",
                           (business_id, f"تسليم من الطلب {order['order_no']}: {listing}"))
    flash("تم تسجيل التسليم الجزئي، والباقي محفوظ على الطلب." if left else "تم تسليم جميع القطع وإغلاق الطلب.", "success")
    return back


@app.post("/orders/<int:order_id>/deliver/undo")
@login_required
def undo_delivery(order_id):
    business_id = current_business_id()
    back = redirect(url_for("order_detail", order_id=order_id))
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        order = connection.execute("SELECT * FROM orders WHERE id=? AND business_id=?", (order_id, business_id)).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        last = connection.execute("SELECT MAX(batch) FROM order_deliveries WHERE order_id=?", (order_id,)).fetchone()[0]
        if request.form.get("batch") != str(last) or not undo_last_batch(connection, order_id):
            flash("لا يمكن التراجع عن هذا التسليم.", "error")
            return back
        still = connection.execute("SELECT COALESCE(SUM(delivered_qty),0) FROM order_items WHERE order_id=?", (order_id,)).fetchone()[0]
        connection.execute("UPDATE orders SET status=?,delivered_at=NULL WHERE id=?", (PARTIAL_STATUS if still > QTY_EPS else "جاهز", order_id))
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'delivery_undone',?)",
                           (business_id, f"تراجع عن آخر تسليم في الطلب {order['order_no']}"))
    flash("تم التراجع عن آخر تسليم وإعادة القطع إلى الطلب.", "success")
    return back


@app.post("/orders/<int:order_id>/edit")
@login_required
def edit_order(order_id):
    business_id = current_business_id()
    names = request.form.getlist("item_name[]")
    quantities = request.form.getlist("quantity[]")
    units = request.form.getlist("unit[]")
    prices = request.form.getlist("unit_price[]")
    notes = request.form.getlist("item_note[]")
    item_ids = request.form.getlist("item_id[]")
    prepared = []
    for index, raw_name in enumerate(names):
        name = raw_name.strip()
        if not name:
            continue
        unit = (units[index] if index < len(units) else "قطعة").strip() or "قطعة"
        try:
            quantity, unit_price = form_number("", None, source=quantities[index]), form_number("", None, source=prices[index])
            if quantity is None or unit_price is None:
                raise ValueError
            quantity, unit_price = max(quantity, 0.01), max(unit_price, 0)
        except (ValueError, IndexError):
            flash("تحقق من الكمية والسعر في بنود الفاتورة.", "error")
            return redirect(url_for("order_detail", order_id=order_id))
        if unit == "قطعة":
            quantity = float(max(int(round(quantity)), 1))
        note = (notes[index] if index < len(notes) else "").strip()
        raw_id = item_ids[index] if len(item_ids) == len(names) else ""
        prepared.append((name, quantity, unit, unit_price, quantity * unit_price, note, int(raw_id) if raw_id.isdecimal() else None))
    if not prepared:
        flash("يجب أن تحتوي الفاتورة على بند واحد على الأقل.", "error")
        return redirect(url_for("order_detail", order_id=order_id))
    discount = form_number("discount")
    if discount is None:
        flash("أدخل قيمة خصم صحيحة.", "error")
        return redirect(url_for("order_detail", order_id=order_id))
    discount = max(discount, 0)
    subtotal = sum(item[4] for item in prepared)
    total = max(subtotal - discount, 0)
    try:
        due_date = requested_due_date()
    except (TypeError, ValueError):
        flash("تحقق من يوم وشهر وسنة ووقت التسليم.", "error")
        return redirect(url_for("order_detail", order_id=order_id))
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        order = connection.execute("SELECT * FROM orders WHERE id=? AND business_id=?", (order_id, business_id)).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        if total < order["paid"]:
            flash("لا يمكن جعل إجمالي الفاتورة أقل من المبلغ المقبوض. عدّل الدفعات أولاً.", "error")
            return redirect(url_for("order_detail", order_id=order_id))
        # Lines keep their identity, so what was already handed over stays recorded.
        old_items = {row["id"]: row for row in connection.execute("SELECT * FROM order_items WHERE order_id=?", (order_id,))}
        closed = order["status"] == "تم التسليم"
        kept, rows = set(), []
        for name, quantity, unit, price, line_total, note, item_id in prepared:
            old = old_items.get(item_id) if item_id not in kept else None
            delivered = quantity if closed else old["delivered_qty"] if old else 0
            if old:
                kept.add(item_id)
                if not closed and delivered > QTY_EPS and (quantity + QTY_EPS < delivered or unit != old["unit"]):
                    flash(f"تسلّم الزبون {qty(delivered)} {old['unit']} من «{old['service_name']}»، فلا يمكن جعل الكمية أقل منها أو تغيير الوحدة.", "error")
                    return redirect(url_for("order_detail", order_id=order_id))
            rows.append((old["id"] if old else None, order_id, old["service_id"] if old else None, name, quantity, unit, price, line_total, note, delivered))
        if not closed and any(old["delivered_qty"] > QTY_EPS for item_id, old in old_items.items() if item_id not in kept):
            flash("لا يمكن حذف بند تسلّم الزبون منه قطع. تراجع عن التسليم أولاً.", "error")
            return redirect(url_for("order_detail", order_id=order_id))
        connection.execute("DELETE FROM order_items WHERE order_id=?", (order_id,))
        connection.executemany(
            """INSERT INTO order_items(id,order_id,service_id,service_name,quantity,unit,unit_price,line_total,item_note,delivered_qty)
               VALUES(?,?,?,?,?,?,?,?,?,?)""", rows)
        if not closed and all(row[4] - row[9] <= QTY_EPS for row in rows):
            connection.execute("UPDATE orders SET status='تم التسليم',delivered_at=? WHERE id=?", (local_stamp(), order_id))
        connection.execute(
            "UPDATE orders SET due_date=?,discount=?,subtotal=?,total=?,notes=? WHERE id=?",
            (due_date, discount, subtotal, total, request.form.get("notes", "").strip(), order_id),
        )
        connection.execute(
            "INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'order_edited',?)",
            (business_id, f"تعديل الفاتورة {order['order_no']} من {order['total']:.2f} إلى {total:.2f}"),
        )
    flash("تم تحديث الفاتورة وإعادة احتساب المبلغ.", "success")
    return redirect(url_for("order_detail", order_id=order_id))


@app.post("/orders/<int:order_id>/due-date")
@login_required
def update_due_date(order_id):
    business_id = current_business_id()
    try:
        due_date = requested_due_date()
    except (TypeError, ValueError):
        flash("تحقق من يوم وشهر وسنة ووقت التسليم.", "error")
        return redirect(url_for("order_detail", order_id=order_id))
    with db() as connection:
        order = connection.execute(
            "SELECT order_no,due_date FROM orders WHERE id=? AND business_id=?",
            (order_id, business_id),
        ).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        connection.execute(
            "UPDATE orders SET due_date=? WHERE id=? AND business_id=?",
            (due_date, order_id, business_id),
        )
        connection.execute(
            "INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'due_date_changed',?)",
            (business_id, f"تغيير موعد تسليم {order['order_no']} من {order['due_date'] or 'غير محدد'} إلى {due_date or 'غير محدد'}"),
        )
    flash("تم تحديث موعد التسليم.", "success")
    return redirect(url_for("order_detail", order_id=order_id))


@app.post("/orders/<int:order_id>/status")
@login_required
def update_status(order_id):
    business_id = current_business_id()
    status = request.form.get("status")
    if not status:  # "partial delivery" is shown as the current status but cannot be chosen
        flash("اختر حالة جديدة للطلب، ثم اضغط «تحديث الحالة».", "error")
        return redirect(url_for("order_detail", order_id=order_id))
    if status not in {"مستلم", "قيد التنظيف", "جاهز", "تم التسليم", "إعادة تنظيف"}:
        return message_page("حالة غير صحيحة", "يرجى العودة إلى الطلب واختيار الحالة مرة أخرى."), 400
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        order = connection.execute("SELECT status FROM orders WHERE id=? AND business_id=?", (order_id, business_id)).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        if status == "تم التسليم":
            left = remaining_items(connection.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY id", (order_id,)).fetchall())
            if left:
                hand_over(connection, business_id, order_id, left)
        elif order["status"] == "تم التسليم":
            # Closed by mistake: take back the last handover only. Back for re-cleaning: all pieces are in the shop again.
            if status == "إعادة تنظيف" or not undo_last_batch(connection, order_id):
                connection.execute("UPDATE order_items SET delivered_qty=0 WHERE order_id=?", (order_id,))
        connection.execute(
            "UPDATE orders SET status=?,delivered_at=CASE WHEN ?='تم التسليم' THEN COALESCE(delivered_at,local_now()) END WHERE id=?",
            (status, status, order_id))
        if status == "جاهز":
            if order["status"] != "جاهز":
                connection.execute("UPDATE orders SET ready_at=local_now() WHERE id=?", (order_id,))
        elif status != "تم التسليم":  # back to work: not ready, and not on its stand any more
            connection.execute("UPDATE orders SET ready_at=NULL,location=NULL WHERE id=?", (order_id,))
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'status_changed',?)", (business_id, f"تغيير حالة الطلب {order_id} إلى {status}"))
    flash("تم تحديث حالة الطلب.", "success")
    if request.form.get("return") == "today":
        return redirect(url_for("deliveries_today"))
    return redirect(url_for("order_detail", order_id=order_id))


READY_SQL = "(o.status='جاهز' OR (o.status='تسليم جزئي' AND o.ready_at IS NOT NULL))"


def is_ready(order):
    return order["status"] == "جاهز" or (order["status"] == PARTIAL_STATUS and bool(order["ready_at"]))


def recent_locations(connection, business_id):
    """Stands this laundry used lately, to pick with one tap."""
    return sorted(row[0] for row in connection.execute(
        "SELECT location FROM orders WHERE business_id=? AND location IS NOT NULL GROUP BY location ORDER BY MAX(ready_at) DESC LIMIT 12", (business_id,)))


@app.post("/orders/<int:order_id>/ready")
@login_required
def mark_ready(order_id):
    """The pieces are ready, and where they hang. Sent again later, it only moves them to another stand."""
    location = " ".join(request.form.get("location", "").split())[:20].upper() or None
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        order = connection.execute("SELECT status,ready_at,order_no FROM orders WHERE id=? AND business_id=?", (order_id, current_business_id())).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        if order["status"] == "تم التسليم":
            flash("تم تسليم هذا الطلب للزبون.", "error")
            return redirect(url_for("order_detail", order_id=order_id))
        was_ready = is_ready(order)
        connection.execute(
            "UPDATE orders SET status=CASE WHEN status=? THEN status ELSE 'جاهز' END,ready_at=COALESCE(CASE WHEN ? THEN ready_at END,local_now()),location=? WHERE id=?",
            (PARTIAL_STATUS, was_ready, location, order_id))
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'order_ready',?)",
                           (current_business_id(), f"{order['order_no']} جاهز" + (f"، المكان {location}" if location else "")))
    flash("تم حفظ المكان." if was_ready else "تم الحفظ. القطع جاهزة للاستلام.", "success")
    return redirect(url_for("deliveries_today") if request.form.get("return") == "today" else url_for("order_detail", order_id=order_id))


# "مستلم" and "تم التسليم" look alike, so the screen says from whom and to whom. The stored value stays the same.
STATUS_LABELS = {"مستلم": "مستلم من الزبون", "تم التسليم": "تم التسليم للزبون"}


@app.template_filter("status_label")
def status_label(status):
    return STATUS_LABELS.get(status, status)


LEFT_SQL = """(SELECT GROUP_CONCAT(i.service_name || ' × ' || ROUND(i.quantity-i.delivered_qty,3),'|') FROM order_items i
                   WHERE i.order_id=o.id AND i.quantity-i.delivered_qty>0.0005
                     AND EXISTS(SELECT 1 FROM order_items d WHERE d.order_id=o.id AND d.delivered_qty>0.0005)) left_text,
                  (SELECT CASE WHEN SUM(i.unit!='قطعة')=0 THEN SUM(i.quantity-i.delivered_qty) END FROM order_items i
                   WHERE i.order_id=o.id AND i.quantity-i.delivered_qty>0.0005) left_pieces"""


def today_deliveries(connection, business_id):
    """Orders waiting today (due today, or older and still here), plus the ones really handed over today."""
    return connection.execute(
        f"""SELECT o.id,o.order_no,o.status,o.due_date,o.delivered_at,o.total,o.paid,o.ready_at,o.ready_msg_at,o.location,c.name customer_name,
                  COALESCE(c.display_phone,'') customer_phone,
                  {LEFT_SQL},
                  CAST((julianday(o.due_date)-julianday(local_now()))*24*60 AS INTEGER) minutes_left
           FROM orders o JOIN customers c ON c.id=o.customer_id
           WHERE o.business_id=?
             AND CASE WHEN o.status='تم التسليم' THEN date(o.delivered_at)=date(local_now())
                      ELSE date(o.due_date)<=date(local_now())
                           OR (o.due_date IS NULL AND o.status='تسليم جزئي') END
           ORDER BY o.due_date IS NULL, o.due_date, o.id""",
        (business_id,),
    ).fetchall()


def message_sent_at(order):
    """When the customer was told these pieces are ready; empty if they were not, or the order went back to work since."""
    sent, ready = order["ready_msg_at"], order["ready_at"]
    return f"{date_dmy(sent)} {sent[11:16]}" if sent and (not ready or sent >= ready) else ""


@app.post("/orders/<int:order_id>/message-sent")
@login_required
def ready_message_sent(order_id):
    with db() as connection:
        order = connection.execute("SELECT * FROM orders WHERE id=? AND business_id=?", (order_id, current_business_id())).fetchone()
        if not order or not is_ready(order):
            return jsonify(ok=False), 404
        connection.execute("UPDATE orders SET ready_msg_at=local_now() WHERE id=?", (order_id,))
        order = connection.execute("SELECT ready_at,ready_msg_at FROM orders WHERE id=?", (order_id,)).fetchone()
    return jsonify(ok=True, sent=message_sent_at(order))


def whatsapp_ready_link(order, profile):
    if order["left_text"]:
        return whatsapp_partial_link(order, order["left_pieces"], profile)
    return customer_whatsapp(order["customer_phone"], f"مرحبا {order['customer_name'].split()[0]}، طلبك "
                                                      f"جاهز للاستلام من {profile['business_name']}.")


@app.get("/deliveries")
@login_required
def deliveries_today():
    with db() as connection:
        profile = business_profile(connection)
        rows = today_deliveries(connection, current_business_id())
    today_iso = today()
    items = []
    for row in rows:
        item = dict(row)
        item["overdue_day"] = bool(row["due_date"]) and row["due_date"][:10] < today_iso
        item["left_lines"] = [re.sub(r"\.0$", "", line) for line in (row["left_text"] or "").split("|") if line]
        item["late"] = row["status"] != "تم التسليم" and row["minutes_left"] is not None and row["minutes_left"] < 0
        item["ready"] = is_ready(row)
        item["whatsapp"] = whatsapp_ready_link(row, profile) if item["ready"] else ""
        item["sent_at"] = message_sent_at(row)
        items.append(item)
    pending = [i for i in items if i["status"] != "تم التسليم"]
    delivered = sorted((i for i in items if i["status"] == "تم التسليم"), key=lambda i: i["delivered_at"], reverse=True)
    return render_template("deliveries.html", waiting=pending, delivered=delivered, pending_count=len(pending), delivered_count=len(delivered))


@app.get("/api/deliveries")
@login_required
def deliveries_api():
    with db() as connection:
        rows = today_deliveries(connection, current_business_id())
    pending = [dict(r) for r in rows if r["status"] != "تم التسليم" and r["due_date"]]
    return jsonify(
        today=today(),
        count=len(pending),
        orders=[{"id": r["id"], "order_no": r["order_no"], "customer": r["customer_name"], "status": r["status"],
                 "due": r["due_date"], "minutes_left": r["minutes_left"],
                 "url": url_for("order_detail", order_id=r["id"])} for r in pending],
    )


@app.post("/orders/<int:order_id>/payments")
@login_required
def add_payment(order_id):
    business_id = current_business_id()
    amount = form_number("amount")
    if amount is None:
        flash("أدخل مبلغ الدفعة بالأرقام.", "error")
        return redirect(url_for("order_detail", order_id=order_id))
    with db() as connection:
        order = connection.execute("SELECT * FROM orders WHERE id=? AND business_id=?", (order_id, business_id)).fetchone()
        if not order:
            return message_page("الطلب غير موجود"), 404
        remaining = max(order["total"] - order["paid"], 0)
        if amount <= 0 or amount > remaining + 0.001:
            flash("قيمة الدفعة غير صحيحة أو أكبر من المبلغ المتبقي.", "error")
            return redirect(url_for("order_detail", order_id=order_id))
        method = request.form.get("payment_method", "نقدي")
        connection.execute("INSERT INTO payments(paid_at,business_id,order_id,amount,payment_method,note,created_by) VALUES(local_now(),?,?,?,?,?,?)", (business_id, order_id, amount, method, request.form.get("note", "").strip(), staff_name()))
        connection.execute("UPDATE orders SET paid=paid+? WHERE id=? AND business_id=?", (amount, order_id, business_id))
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'payment_added',?)", (business_id, f"قبض {amount:.2f} للطلب {order['order_no']}"))
    flash("تم تسجيل الدفعة في صندوق اليوم.", "success")
    if request.form.get("back") == "debts":
        return redirect(url_for("debts"))
    return redirect(url_for("order_detail", order_id=order_id))


@app.post("/expenses")
@login_required
def create_expense():
    business_id = current_business_id()
    try:
        expense_date = requested_calendar_date("expense_date")
    except (TypeError, ValueError):
        flash("أدخل تاريخًا صحيحًا بالترتيب: يوم، شهر، سنة.", "error")
        return redirect(url_for("cash_accounts", date=today()))
    amount = form_number("amount")
    if amount is None or amount <= 0:
        flash("أدخل مبلغ مصروف صحيحًا.", "error")
        return redirect(url_for("cash_accounts", date=expense_date))
    with db() as connection:
        connection.execute(
            "INSERT INTO expenses(created_at,business_id,expense_date,category,amount,note) VALUES(local_now(),?,?,?,?,?)",
            (business_id, expense_date, request.form.get("category", "أخرى"), amount, request.form.get("note", "").strip()),
        )
    flash("تم تسجيل المصروف.", "success")
    return redirect(url_for("cash_accounts", date=expense_date))


@app.post("/cash/close")
@login_required
def close_cash():
    business_id = current_business_id()
    selected_date = request.form.get("closing_date", today())
    actual = form_number("actual_cash")
    opening = form_number("opening_cash")
    if actual is None or opening is None:
        flash("أدخل مبالغ الصندوق بالأرقام.", "error")
        return redirect(url_for("cash_accounts", date=selected_date))
    with db() as connection:
        total_received = connection.execute(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE business_id=? AND date(paid_at)=?",
            (business_id, selected_date),
        ).fetchone()[0]
        cash_received = connection.execute(
            "SELECT COALESCE(SUM(amount),0) FROM payments WHERE business_id=? AND date(paid_at)=? AND payment_method='نقدي'",
            (business_id, selected_date),
        ).fetchone()[0]
        expense_total = connection.execute(
            "SELECT COALESCE(SUM(amount),0) FROM expenses WHERE business_id=? AND expense_date=?",
            (business_id, selected_date),
        ).fetchone()[0]
        non_cash_received = total_received - cash_received
        expected_cash = opening + cash_received - expense_total
        cash_difference = actual - expected_cash
        connection.execute(
            """INSERT INTO cash_days(
                   business_id,closing_date,opening_cash,actual_cash,total_received,cash_received,
                   non_cash_received,expense_total,expected_cash,cash_difference,note,closed_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(business_id,closing_date) DO UPDATE SET
               opening_cash=excluded.opening_cash,actual_cash=excluded.actual_cash,
               total_received=excluded.total_received,cash_received=excluded.cash_received,
               non_cash_received=excluded.non_cash_received,expense_total=excluded.expense_total,
               expected_cash=excluded.expected_cash,cash_difference=excluded.cash_difference,
               note=excluded.note,closed_at=excluded.closed_at""",
            (
                business_id, selected_date, opening, actual, total_received, cash_received,
                non_cash_received, expense_total, expected_cash, cash_difference,
                request.form.get("note", ""), local_now().isoformat(timespec="seconds"),
            ),
        )
    flash("تم إقفال الصندوق وحفظ المبلغ الفعلي.", "success")
    return redirect(url_for("cash_accounts", date=selected_date))


@app.get("/settings/services")
@login_required
def service_settings():
    with db() as connection:
        services = connection.execute("SELECT * FROM services WHERE business_id=? ORDER BY category,sort_order,id", (current_business_id(),)).fetchall()
    categories = list(dict.fromkeys(service["category"] for service in services))
    return render_template("services.html", services=services, categories=categories)


@app.get("/settings/business")
@login_required
def business_settings():
    with db() as connection:
        profile = business_profile(connection)
        staff = connection.execute("SELECT id,full_name,phone FROM users WHERE business_id=? AND role='staff' ORDER BY id",
                                   (current_business_id(),)).fetchall()
    return render_template("business.html", staff=staff, staff_limit=STAFF_LIMIT, new_staff=session.pop("new_staff", None), profile=profile, currencies=CURRENCIES, printer_types=PRINTER_TYPES)


@app.post("/settings/business")
@login_required
def save_business_settings():
    values = {
        "business_name": request.form.get("business_name", "").strip(),
        "business_phone": request.form.get("business_phone", "").strip(),
        "business_address": request.form.get("business_address", "").strip(),
        "invoice_note": request.form.get("invoice_note", "").strip(),
    }
    if not values["business_name"]:
        flash("أدخل اسم المغسلة.", "error")
        return redirect(url_for("business_settings"))
    with db() as connection:
        old_currency = connection.execute("SELECT currency FROM businesses WHERE id=?", (current_business_id(),)).fetchone()["currency"]
        currency = request.form.get("currency", old_currency)
        printer_type = request.form.get("printer_type", "a4")
        if printer_type not in PRINTER_TYPES:
            printer_type = "a4"
        if currency not in CURRENCIES:
            flash("اختر عملة من القائمة.", "error")
            return redirect(url_for("business_settings"))
        connection.execute(
            "UPDATE businesses SET name=?,phone=?,address=?,invoice_note=?,currency=?,timezone=?,printer_type=? WHERE id=?",
            (values["business_name"], values["business_phone"], values["business_address"], values["invoice_note"], currency,
             CURRENCY_TIMEZONE[currency], printer_type, current_business_id()),
        )
        connection.execute(
            "INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'business_updated',?)",
            (current_business_id(), f"تحديث بيانات المغسلة: {values['business_name']}"),
        )
        if currency != old_currency:
            connection.execute(
                "INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'currency_changed',?)",
                (current_business_id(), f"تغيير العملة من {CURRENCIES.get(old_currency, CURRENCIES[DEFAULT_CURRENCY])['name']} إلى {CURRENCIES[currency]['name']}"),
            )
    flash("تم حفظ بيانات المغسلة وستظهر على الفواتير.", "success")
    return redirect(url_for("business_settings"))


LOGO_MAX_BYTES = 5 * 1024 * 1024
LOGO_MAX_SIDE = 600


def clean_logo(raw):
    """Re-draw an uploaded logo as a small PNG. Anything that is not a real picture is refused."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 25_000_000
    try:
        with Image.open(io.BytesIO(raw)) as picture:
            if picture.format not in {"PNG", "JPEG", "WEBP", "GIF"}:
                return None
            picture.draft("RGB", (LOGO_MAX_SIDE * 2, LOGO_MAX_SIDE * 2))
            picture.thumbnail((LOGO_MAX_SIDE, LOGO_MAX_SIDE))
            picture = ImageOps.exif_transpose(picture)
            picture = picture.convert("RGBA")
            bounds = picture.getbbox()
            if bounds:
                picture = picture.crop(bounds)
            output = io.BytesIO()
            picture.save(output, "PNG", optimize=True)
            return output.getvalue()
    except Exception:
        return None


@app.post("/settings/logo")
@login_required
def save_business_logo():
    upload = request.files.get("logo")
    raw = upload.read(LOGO_MAX_BYTES + 1) if upload else b""
    if not raw:
        flash("اختر صورة الشعار أولاً.", "error")
        return redirect(url_for("business_settings") + "#logo")
    if len(raw) > LOGO_MAX_BYTES:
        flash("صورة الشعار كبيرة. الحد الأقصى 5 ميغا.", "error")
        return redirect(url_for("business_settings") + "#logo")
    image = clean_logo(raw)
    if not image:
        flash("الملف ليس صورة. ارفع الشعار بصيغة PNG أو JPG.", "error")
        return redirect(url_for("business_settings") + "#logo")
    with db() as connection:
        connection.execute(
            "INSERT INTO business_logos(business_id,image,updated_at) VALUES(?,?,?) "
            "ON CONFLICT(business_id) DO UPDATE SET image=excluded.image,updated_at=excluded.updated_at",
            (current_business_id(), image, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")),
        )
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'logo_updated','تحديث شعار المغسلة')",
                           (current_business_id(),))
    flash("تم حفظ الشعار، وسيظهر في البرنامج وعلى الفواتير.", "success")
    return redirect(url_for("business_settings") + "#logo")


@app.post("/settings/logo/delete")
@login_required
def delete_business_logo():
    with db() as connection:
        connection.execute("DELETE FROM business_logos WHERE business_id=?", (current_business_id(),))
    flash("تم حذف الشعار، وسيظهر شعار FLEX بدلاً منه.", "success")
    return redirect(url_for("business_settings") + "#logo")


@app.get("/business-logo")
@login_required
def business_logo():
    with db() as connection:
        row = connection.execute("SELECT image FROM business_logos WHERE business_id=?", (current_business_id(),)).fetchone()
    if not row:
        return ("", 404)
    response = send_file(io.BytesIO(row["image"]), mimetype="image/png", max_age=31536000)
    response.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def show_staff_login(name, phone, password):
    """Kept for the next page only, so the owner can send it to the worker."""
    prefix = next((code for code, _ in PHONE_PREFIXES if phone.startswith("+" + code)), "970")
    text = (f"مرحبا {name}، هذا حسابك على برنامج FLEX.\nرابط الدخول: https://rtstudio.store/flex/login\n"
            f"اختر المقدمة: 00{prefix}\nرقم الهاتف: {phone[1 + len(prefix):]}\nكلمة المرور: {password}")
    from urllib.parse import quote
    session["new_staff"] = {"name": name, "phone": phone, "password": password,
                            "whatsapp": f"https://wa.me/{phone[1:]}?text={quote(text)}"}


@app.post("/settings/staff")
@login_required
def create_staff():
    back = redirect(url_for("business_settings") + "#staff")
    name = " ".join(request.form.get("full_name", "").split())[:80]
    phone, local_phone = normalized_phone(request.form.get("phone_prefix"), request.form.get("phone", ""))
    if not name or not 8 <= len(local_phone) <= 12:
        flash("أدخل اسم الموظف ورقم هاتف صحيحاً.", "error")
        return back
    password = temporary_password()
    with db() as connection:
        connection.execute("BEGIN IMMEDIATE")
        if connection.execute("SELECT COUNT(*) FROM users WHERE business_id=? AND role='staff'", (current_business_id(),)).fetchone()[0] >= STAFF_LIMIT:
            flash("يوجد حساب موظف مسبقاً. احذفه أولاً لإنشاء حساب لموظف آخر.", "error")
            return back
        if connection.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
            flash("هذا الرقم مسجّل على FLEX. استخدم رقماً آخر للموظف.", "error")
            return back
        connection.execute("INSERT INTO users(business_id,full_name,phone,password_hash,role) VALUES(?,?,?,?,'staff')",
                           (current_business_id(), name, phone, generate_password_hash(password)))
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'staff_created',?)",
                           (current_business_id(), f"حساب جديد للموظف {name}"))
    show_staff_login(name, phone, password)
    return back


@app.post("/settings/staff/<int:user_id>/<any(password,delete):action>")
@login_required
def manage_staff(user_id, action):
    with db() as connection:
        worker = connection.execute("SELECT * FROM users WHERE id=? AND business_id=? AND role='staff'", (user_id, current_business_id())).fetchone()
        if not worker:
            return message_page("الحساب غير موجود"), 404
        connection.execute("DELETE FROM login_failures WHERE phone=?", (worker["phone"],))
        if action == "delete":
            connection.execute("DELETE FROM users WHERE id=?", (user_id,))
            flash(f"تم حذف حساب {worker['full_name']}، ولم يعد بإمكانه الدخول. الطلبات التي سجّلها محفوظة.", "success")
        else:
            password = temporary_password()
            connection.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(password), user_id))
            show_staff_login(worker["full_name"], worker["phone"], password)
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,?,?)",
                           (current_business_id(), f"staff_{action}", f"حساب الموظف {worker['full_name']}"))
    return redirect(url_for("business_settings") + "#staff")


@app.post("/settings/password")
@login_required
def change_password():
    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    with db() as connection:
        user = connection.execute("SELECT * FROM users WHERE id=? AND business_id=?", (session.get("user_id"), current_business_id())).fetchone()
        if not user or not check_password_hash(user["password_hash"], current):
            flash("كلمة المرور الحالية غير صحيحة.", "error")
            return redirect(url_for("business_settings") + "#password")
        problem = password_problem(new, request.form.get("new_password_confirm", ""))
        if problem:
            flash(problem, "error")
            return redirect(url_for("business_settings") + "#password")
        new_hash = generate_password_hash(new)
        connection.execute("UPDATE users SET password_hash=? WHERE id=?", (new_hash, user["id"]))
        session["pw"] = password_fingerprint(new_hash)
        connection.execute(
            "INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'password_changed',?)",
            (current_business_id(), "تغيير كلمة المرور"),
        )
    flash("تم تغيير كلمة المرور.", "success")
    return redirect(url_for("business_settings") + "#password")


@app.post("/settings/services")
@login_required
def add_service():
    category = request.form.get("category", "").strip()
    name = request.form.get("name", "").strip()
    unit = request.form.get("unit", "قطعة").strip() or "قطعة"
    price = form_number("price", None)
    if not category or not name or price is None or price < 0:
        flash("أدخل الفئة واسم الخدمة وسعرًا صحيحًا بالأرقام.", "error")
        return redirect(url_for("service_settings"))
    with db() as connection:
        connection.execute(
            "INSERT INTO services(business_id,category,name,treatment,unit,price) VALUES(?,?,?,?,?,?)",
            (current_business_id(), category, name, request.form.get("treatment", "حسب الوصف").strip() or "حسب الوصف", unit, price),
        )
    flash("تمت إضافة الخدمة.", "success")
    return redirect(url_for("service_settings"))


@app.post("/settings/services/<int:service_id>")
@login_required
def edit_service(service_id):
    category = request.form.get("category", "").strip()
    name = request.form.get("name", "").strip()
    unit = request.form.get("unit", "قطعة").strip() or "قطعة"
    price = form_number("price", None)
    if not category or not name or price is None or price < 0:
        flash("أدخل الفئة واسم الخدمة وسعرًا صحيحًا بالأرقام.", "error")
        return redirect(url_for("service_settings"))
    with db() as connection:
        old = connection.execute("SELECT * FROM services WHERE id=? AND business_id=?", (service_id, current_business_id())).fetchone()
        if not old:
            return message_page("الخدمة غير موجودة"), 404
        connection.execute(
            "UPDATE services SET category=?,name=?,treatment=?,unit=?,price=?,active=? WHERE id=? AND business_id=?",
            (category, name, request.form.get("treatment", "حسب الوصف").strip() or "حسب الوصف", unit, price, 1 if request.form.get("active") else 0, service_id, current_business_id()),
        )
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'price_changed',?)", (current_business_id(), f"تعديل {old['name']} من {old['price']:.2f} إلى {price:.2f}"))
    flash("تم تحديث الخدمة والسعر الجديد سيطبق على الطلبات الجديدة فقط.", "success")
    return redirect(url_for("service_settings"))


@app.post("/settings/services/delete")
@login_required
def delete_services():
    """Remove one or more lines from this laundry's price list. Orders keep their own copy of name and price."""
    business_id = current_business_id()
    ids = sorted({int(value) for value in request.form.getlist("service_id") if value.isdecimal() and len(value) < 16})
    if not ids:
        flash("اختر خدمة واحدة على الأقل للحذف.", "error")
        return redirect(url_for("service_settings"))
    removed = []
    with db() as connection:
        for service_id in ids:
            row = connection.execute("SELECT name,treatment FROM services WHERE id=? AND business_id=?", (service_id, business_id)).fetchone()
            if row:
                connection.execute("DELETE FROM services WHERE id=? AND business_id=?", (service_id, business_id))
                removed.append(f"{row['name']} ({row['treatment']})")
        if not removed:
            return message_page("الخدمة غير موجودة"), 404
        connection.execute("INSERT INTO audit_log(created_at,business_id,event_type,summary) VALUES(local_now(),?,'services_deleted',?)",
                           (business_id, "حذف من قائمة الأسعار: " + "، ".join(removed)))
    flash(f"تم حذف «{removed[0]}» من القائمة." if len(removed) == 1 else f"تم حذف {len(removed)} خدمات من القائمة.", "success")
    return redirect(url_for("service_settings"))


@app.post("/settings/services/restore")
@login_required
def restore_services():
    """Bring back ready-made services that are missing. Existing lines and their prices are not touched."""
    business_id = current_business_id()
    with db() as connection:
        added = connection.execute(
            """INSERT INTO services(business_id,category,name,treatment,unit,price,sort_order)
               SELECT ?,s.category,s.name,s.treatment,s.unit,s.price,s.sort_order FROM services s
               WHERE s.business_id IS NULL AND s.active=1 AND NOT EXISTS(
                   SELECT 1 FROM services mine WHERE mine.business_id=? AND mine.name=s.name AND mine.treatment=s.treatment)""",
            (business_id, business_id)).rowcount
    flash(f"تمت استعادة {added} خدمات من القائمة الجاهزة. يرجى مراجعة أسعارها." if added else "جميع خدمات القائمة الجاهزة موجودة لديك.", "success")
    return redirect(url_for("service_settings"))


@app.get("/reports/export.xlsx")
@login_required
def export_report():
    business_id = current_business_id()
    start = request.args.get("start", today())
    end = request.args.get("end", start)
    with db() as connection:
        orders = connection.execute(
            """SELECT o.*,c.name customer_name,COALESCE(c.display_phone,c.phone) customer_phone,
                      (SELECT GROUP_CONCAT(i.service_name || ' × ' || ROUND(i.quantity-i.delivered_qty,3),'، ') FROM order_items i
                       WHERE i.order_id=o.id AND i.quantity-i.delivered_qty>0.0005) left_text
               FROM orders o JOIN customers c ON c.id=o.customer_id
               WHERE o.business_id=? AND date(o.created_at) BETWEEN ? AND ? ORDER BY o.id""", (business_id, start, end)
        ).fetchall()
        expenses = connection.execute(
            "SELECT * FROM expenses WHERE business_id=? AND expense_date BETWEEN ? AND ? ORDER BY expense_date,id", (business_id, start, end)
        ).fetchall()
        currency = business_profile(connection)
        payments = connection.execute(
            """SELECT p.*,o.order_no,c.name customer_name FROM payments p
               JOIN orders o ON o.id=p.order_id JOIN customers c ON c.id=o.customer_id
               WHERE p.business_id=? AND date(p.paid_at) BETWEEN ? AND ? ORDER BY p.paid_at,p.id""", (business_id, start, end)
        ).fetchall()
    workbook = Workbook()
    orders_sheet = workbook.active
    orders_sheet.title = "الطلبات"
    order_headers = ["رقم الطلب", "التاريخ", "الزبون", "الهاتف", "الحالة", "الإجمالي", "المدفوع", "المتبقي", "موعد التسليم", "قطع لم تُسلَّم"]
    orders_sheet.append(order_headers)
    for row in orders:
        orders_sheet.append(safe_cells([row["order_no"], datetime_dmy(row["created_at"]), row["customer_name"], row["customer_phone"], row["status"], row["total"], row["paid"], row["total"]-row["paid"], datetime_dmy(row["due_date"]), re.sub(r"\.0(?=،|$)", "", row["left_text"] or "")]))
    expense_sheet = workbook.create_sheet("المصروفات")
    expense_sheet.append(["التاريخ", "التصنيف", "المبلغ", "الملاحظة"])
    for row in expenses:
        expense_sheet.append(safe_cells([date_dmy(row["expense_date"]), row["category"], row["amount"], row["note"]]))
    payments_sheet = workbook.create_sheet("المقبوضات")
    payments_sheet.append(["التاريخ", "رقم الطلب", "الزبون", "المبلغ", "طريقة الدفع", "الملاحظة"])
    for row in payments:
        payments_sheet.append(safe_cells([row["paid_at"], row["order_no"], row["customer_name"], row["amount"], row["payment_method"], row["note"]]))
    summary_sheet = workbook.create_sheet("الملخص")
    sales = sum(row["total"] for row in orders)
    received = sum(row["amount"] for row in payments)
    expense_total = sum(row["amount"] for row in expenses)
    summary_sheet.append(["الفترة", f"{start} — {end}"])
    summary_sheet.append(["العملة", f"{currency['currency_name']} ({currency['currency_symbol']})"])
    summary_sheet.append(["إجمالي المبيعات", sales])
    summary_sheet.append(["المقبوض", received])
    summary_sheet.append(["المتبقي", sales-received])
    summary_sheet.append(["المصروفات", expense_total])
    summary_sheet.append(["صافي الحركة النقدية", received-expense_total])
    for sheet in workbook.worksheets:
        sheet.sheet_view.rightToLeft = True
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="269FC2")
            cell.alignment = Alignment(horizontal="center")
        for column in sheet.columns:
            width = min(max(len(str(cell.value or "")) for cell in column) + 3, 34)
            sheet.column_dimensions[column[0].column_letter].width = width
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name=f"FLEX-{start}-{end}.xlsx", mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/api/scan")
@login_required
def scan_order():
    code = request.json.get("code", "").strip().upper()
    match = re.search(r"(?:FLEX-)?(\d{1,9})", code)
    if not match:
        return jsonify(ok=False, message="لم أتعرف على رقم الطلب"), 400
    order_id = int(match.group(1))
    with db() as connection:
        order = connection.execute("SELECT id,order_no,status FROM orders WHERE id=? AND business_id=?", (order_id, current_business_id())).fetchone()
    if not order:
        return jsonify(ok=False, message="الطلب غير موجود"), 404
    return jsonify(ok=True, url=url_for("order_detail", order_id=order["id"]), order_no=order["order_no"])


@app.get("/health")
def health():
    return jsonify(ok=True, app="FLEX")


@app.get("/sw.js")
def service_worker():
    response = send_from_directory(app.static_folder, "sw.js")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["Service-Worker-Allowed"] = "/flex/"
    return response


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "8520")), debug=True)
