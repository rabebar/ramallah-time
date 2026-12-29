"""DebtFlex data: shops, their customers, debts, payments and invoice pictures.

Money is kept in the smallest part of its currency (agorot, fils) as whole numbers, so sums never drift.
Currencies are never converted: every debt and payment stays in the currency it was written in. Used by the app itself and by RT Studio's admin panel.
"""
from __future__ import annotations

import calendar
import io
import os
import re
import secrets
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from werkzeug.security import generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
# On Render the persistent disk is /var/data. Never inside a folder the web server publishes.
_DATA = Path("/var/data") if Path("/var/data").is_dir() else BASE_DIR
DB_PATH = Path(os.getenv("DEBTFLEX_DB_PATH", _DATA / "debtflex.db"))
PHOTO_DIR = Path(os.getenv("DEBTFLEX_PHOTO_DIR", DB_PATH.parent / "debtflex_photos"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

TIMEZONE = ZoneInfo("Asia/Hebron")
TRIAL_DAYS = 3
PRICES = {1: 30, 6: 150, 12: 280}  # shekels
MONTHS = tuple(PRICES)
CURRENCIES = {  # code: (name, sign, decimals)
    "ILS": ("شيقل", "₪", 2), "JOD": ("دينار أردني", "د.أ", 3), "USD": ("دولار", "$", 2),
    "SYP": ("ليرة سورية", "ل.س", 2), "KWD": ("دينار كويتي", "د.ك", 3),
}
PLAN_NAMES = {1: "شهر", 6: "6 شهور", 12: "سنة كاملة"}
KEEP_PHOTO_DAYS = 30  # after the debt is settled or removed
# The disk is shared with FLEX, so pictures stop long before it fills. The debt itself is always saved.
PHOTO_LIMIT_BYTES = int(os.getenv("DEBTFLEX_PHOTO_MB", "500")) * 1024 * 1024
DISK_RESERVE_BYTES = 150 * 1024 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS shops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    trial INTEGER NOT NULL DEFAULT 1,
    ends_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen TEXT,
    currency TEXT NOT NULL DEFAULT 'ILS'
);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL,
    phone TEXT NOT NULL UNIQUE,
    cc TEXT NOT NULL DEFAULT '970',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'owner',
    can_pay INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    norm TEXT NOT NULL,
    tel TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(shop_id, norm)
);
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    amount INTEGER NOT NULL CHECK (amount > 0),
    paid INTEGER NOT NULL DEFAULT 0 CHECK (paid >= 0 AND paid <= amount),
    photo TEXT,
    token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by INTEGER,
    settled_at TEXT,
    deleted_at TEXT,
    currency TEXT NOT NULL DEFAULT 'ILS',
    UNIQUE(shop_id, token)
);
CREATE INDEX IF NOT EXISTS invoices_customer ON invoices(customer_id);
CREATE INDEX IF NOT EXISTS invoices_photo ON invoices(photo) WHERE photo IS NOT NULL;
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    amount INTEGER NOT NULL CHECK (amount > 0),
    token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    created_by INTEGER,
    undone_at TEXT,
    currency TEXT NOT NULL DEFAULT 'ILS',  -- of the debt that went down
    got_amount INTEGER,                    -- what was handed over, when it was in another currency
    got_currency TEXT,
    UNIQUE(shop_id, token)
);
CREATE INDEX IF NOT EXISTS payments_customer ON payments(customer_id);
CREATE TABLE IF NOT EXISTS allocations (
    payment_id INTEGER NOT NULL REFERENCES payments(id) ON DELETE CASCADE,
    invoice_id INTEGER NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    amount INTEGER NOT NULL,
    PRIMARY KEY (payment_id, invoice_id)
);
CREATE TABLE IF NOT EXISTS login_failures (key TEXT NOT NULL, failed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS login_failures_key ON login_failures(key, failed_at);
CREATE TABLE IF NOT EXISTS claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id INTEGER NOT NULL REFERENCES shops(id) ON DELETE CASCADE,
    months INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',
    created_at TEXT NOT NULL,
    decided_at TEXT
);
-- What RT Studio received. Keeps the shop's name, so the accounts stay right after a shop is deleted.
CREATE TABLE IF NOT EXISTS income (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shop_id INTEGER,
    shop_name TEXT NOT NULL,
    months INTEGER,
    amount INTEGER NOT NULL,
    method TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    paid_on TEXT NOT NULL
);
"""


@contextmanager
def db(write=False):
    connection = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield connection
        connection.execute("COMMIT")
    except BaseException:
        connection.execute("ROLLBACK")
        raise
    finally:
        connection.close()


def init_db():
    connection = sqlite3.connect(DB_PATH, timeout=15)
    try:
        connection.executescript(SCHEMA)
        # Databases made before currencies: everything in them is in shekels.
        for table, column, kind in (("shops", "currency", "TEXT NOT NULL DEFAULT 'ILS'"), ("invoices", "currency", "TEXT NOT NULL DEFAULT 'ILS'"),
                                    ("payments", "currency", "TEXT NOT NULL DEFAULT 'ILS'"), ("payments", "got_amount", "INTEGER"), ("payments", "got_currency", "TEXT")):
            if column not in {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}:
                try:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                except sqlite3.OperationalError as error:  # another worker added it at the same moment
                    if "duplicate column" not in str(error):
                        raise
        connection.commit()
    finally:
        connection.close()


def now():
    return datetime.now(TIMEZONE).replace(tzinfo=None, microsecond=0)


def stamp(value=None):
    return (value or now()).strftime("%Y-%m-%d %H:%M:%S")


def parse(value):
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def add_months(start, months):
    month = start.month - 1 + months
    year, month = start.year + month // 12, month % 12 + 1
    return start.replace(year=year, month=month, day=min(start.day, calendar.monthrange(year, month)[1]))


# ---------- text and numbers ----------
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")


def clean_name(value, limit=80):
    return " ".join(str(value or "").split())[:limit]


def norm(name):
    """Two spellings of one name are one customer: أحمد = احمد."""
    text = re.sub(r"[\u064b-\u0652\u0640]", "", clean_name(name)).lower()
    return text.translate(str.maketrans("أإآٱةى", "ااااهي"))


def units(value, currency="ILS"):
    """'44.5' -> 4450 in shekels, '12.750' -> 12750 in dinars. None when it is not a sensible amount."""
    text = str(value if value is not None else "").translate(ARABIC_DIGITS).strip().replace(",", ".")
    places = CURRENCIES[currency][2]
    if not re.fullmatch(r"\d{1,9}(\.\d{1,3})?", text):
        return None
    whole, _, part = text.partition(".")
    if part[places:].strip("0"):
        return None
    return (int(whole) * 10 ** places + int((part + "000")[:places])) or None


def money(value, currency="ILS"):
    """4450 -> '44.50 ₪', 4400 -> '44 ₪'"""
    _, sign, places = CURRENCIES[currency]
    whole, part = divmod(value or 0, 10 ** places)
    part = f"{part:0{places}d}"
    if places == 3 and part.endswith("0"):
        part = part[:2]
    return f"{whole:,}" + (f".{part}" if part.strip("0") else "") + f" {sign}"


def totals(rows):
    """[(currency, amount)] in the fixed order of CURRENCIES."""
    found = {row["currency"]: row["total"] for row in rows}
    return [(code, found[code]) for code in CURRENCIES if found.get(code)]


def local_phone(value):
    """A Palestinian mobile without its prefix: 0599000111 or +970599000111 -> 599000111. None when wrong."""
    digits = re.sub(r"\D", "", str(value or "").translate(ARABIC_DIGITS))
    digits = re.sub(r"^(00)?97[02]", "", digits).lstrip("0")
    return digits if re.fullmatch(r"5\d{8}", digits) else None


def customer_tel(value, cc):
    """International form for WhatsApp. '' for an empty field, None for a wrong number."""
    raw = str(value or "").translate(ARABIC_DIGITS).strip()
    if not raw:
        return ""
    typed = re.match(r"^(?:\+|00)?(97[02])", re.sub(r"[^\d+]", "", raw))
    local = local_phone(raw)
    if local:
        return (typed.group(1) if typed else cc if cc in ("970", "972") else "970") + local
    digits = re.sub(r"\D", "", raw)
    if raw.startswith(("+", "00")):
        digits = digits.removeprefix("00")
        if 9 < len(digits) < 16 and not digits.startswith(("970", "972")):
            return digits
    return None


def new_password():
    """Easy to read over the phone: 3 letters, 5 digits, 2 letters."""
    pick = lambda chars, count: "".join(secrets.choice(chars) for _ in range(count))
    return pick("abcdefghjkmnpqrstuvwxyz", 3) + pick("23456789", 5) + pick("abcdefghjkmnpqrstuvwxyz", 2)


# ---------- shops ----------
def create_shop(connection, shop_name, owner, phone, cc, password, days=TRIAL_DAYS, currency="ILS"):
    start = now()
    shop_id = connection.execute("INSERT INTO shops(name,trial,ends_at,created_at,currency) VALUES(?,1,?,?,?)",
                                 (shop_name, stamp(start + timedelta(days=days)), stamp(start), currency if currency in CURRENCIES else "ILS")).lastrowid
    user_id = connection.execute(
        "INSERT INTO users(shop_id,full_name,phone,cc,password_hash,role,can_pay,created_at) VALUES(?,?,?,?,?,'owner',1,?)",
        (shop_id, owner, phone, cc if cc in ("970", "972") else "970", generate_password_hash(password), stamp(start))).lastrowid
    return shop_id, user_id


def extend(connection, shop_id, months):
    """Adds a paid period. What is left of the current one is kept."""
    shop = connection.execute("SELECT ends_at FROM shops WHERE id=?", (shop_id,)).fetchone()
    end = stamp(add_months(max(now(), parse(shop["ends_at"])), months))
    connection.execute("UPDATE shops SET status='active',trial=0,ends_at=? WHERE id=?", (end, shop_id))
    return end


def is_open(shop):
    return shop["status"] == "active" and parse(shop["ends_at"]) > now()


def owner_of(connection, shop_id):
    return connection.execute("SELECT * FROM users WHERE shop_id=? AND role='owner' ORDER BY id LIMIT 1", (shop_id,)).fetchone()


def delete_shop(connection, shop_id):
    for row in connection.execute("SELECT phone FROM users WHERE shop_id=?", (shop_id,)).fetchall():
        connection.execute("DELETE FROM login_failures WHERE key=?", (row["phone"],))
    return connection.execute("DELETE FROM shops WHERE id=?", (shop_id,)).rowcount


def delete_shop_photos(shop_id):
    shutil.rmtree(PHOTO_DIR / str(int(shop_id)), ignore_errors=True)


def transfer_code(shop_id):
    return f"DEBT {shop_id}"


# ---------- pictures ----------
def photos_size():
    return sum(entry.stat().st_size for entry in PHOTO_DIR.glob("*/*") if entry.is_file()) if PHOTO_DIR.is_dir() else 0


def room_for_photos():
    return shutil.disk_usage(DB_PATH.parent).free > DISK_RESERVE_BYTES and photos_size() < PHOTO_LIMIT_BYTES


def save_photo(shop_id, raw):
    """Redraws the picture small, without the phone's hidden data (place, device). Returns its name; ValueError if not a picture."""
    from PIL import Image, ImageOps
    try:
        image = Image.open(io.BytesIO(raw))
        if image.width * image.height > 40_000_000:
            raise ValueError("too large")
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception as error:
        raise ValueError("not a picture") from error
    folder = PHOTO_DIR / str(int(shop_id))
    folder.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16)
    for suffix, side, quality in (("", 1300, 62), (".t", 260, 55)):
        copy = image.copy()
        copy.thumbnail((side, side * 2))
        part = folder / f"{name}{suffix}.part"
        copy.save(part, "WEBP", quality=quality, method=4)
        part.rename(folder / f"{name}{suffix}.webp")
    return name


def photo_path(shop_id, name, thumb=False):
    return PHOTO_DIR / str(int(shop_id)) / f"{name}{'.t' if thumb else ''}.webp"


def remove_photo(shop_id, name):
    for thumb in (False, True):
        photo_path(shop_id, name, thumb).unlink(missing_ok=True)


def daily_cleanup():
    """Once a day: pictures of debts settled or removed 30 days ago are deleted. The debt line itself stays."""
    today = stamp()[:10]
    limit = stamp(now() - timedelta(days=KEEP_PHOTO_DAYS))
    with db() as connection:
        done = connection.execute("SELECT value FROM settings WHERE key='cleanup'").fetchone()
    if done and done["value"] == today:
        return 0
    with db(write=True) as connection:
        connection.execute("INSERT INTO settings(key,value) VALUES('cleanup',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (today,))
        old = connection.execute(
            "SELECT id,shop_id,photo FROM invoices WHERE photo IS NOT NULL AND (settled_at<? OR deleted_at<?)", (limit, limit)).fetchall()
        connection.executemany("UPDATE invoices SET photo=NULL WHERE id=?", [(row["id"],) for row in old])
        connection.execute("DELETE FROM login_failures WHERE failed_at<?", (stamp(now() - timedelta(days=2)),))
    for row in old:
        remove_photo(row["shop_id"], row["photo"])
    return len(old)
