"""LajnaFlex data: buildings, flats, dues paid, expenses and pictures of receipts. Money is kept in agorot, as whole numbers."""
from __future__ import annotations

import io
import os
import secrets
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path

from debtflex.store import add_months, now, parse, stamp

_DATA = Path("/var/data") if Path("/var/data").is_dir() else Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("LAJNAFLEX_DB_PATH", _DATA / "lajnaflex.db"))
PHOTO_DIR = Path(os.getenv("LAJNAFLEX_PHOTO_DIR", DB_PATH.parent / "lajnaflex_photos"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
VIEWERS = 2  # one person edits, two only read
MAX_FLATS = 240
TRIAL_DAYS = 7
PRICES = {1: 10, 12: 120}  # shekels, for the whole building
PLAN_NAMES = {1: "شهر", 12: "سنة كاملة"}
CATEGORIES = ("نظافة", "صيانة", "كهرباء الدرج", "مصعد", "مياه", "حراسة", "تأمين", "أخرى")
# The disk is shared with FLEX and DebtFlex: pictures stop long before it fills, the numbers are always saved.
PHOTO_LIMIT_BYTES = int(os.getenv("LAJNAFLEX_PHOTO_MB", "300")) * 1024 * 1024
DISK_RESERVE_BYTES = 150 * 1024 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS buildings (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, cc TEXT NOT NULL DEFAULT '970',
    start TEXT NOT NULL, opening INTEGER NOT NULL DEFAULT 0, receipts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, last_seen TEXT,
    status TEXT NOT NULL DEFAULT 'active', trial INTEGER NOT NULL DEFAULT 1, ends_at TEXT NOT NULL DEFAULT '', photo TEXT);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
    full_name TEXT NOT NULL, phone TEXT NOT NULL UNIQUE, cc TEXT NOT NULL DEFAULT '970', password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','viewer')), created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fees (  -- the monthly fee from a month on, so a new fee never changes old months
    building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE, since TEXT NOT NULL, amount INTEGER NOT NULL CHECK (amount >= 0),
    PRIMARY KEY (building_id, since));
CREATE TABLE IF NOT EXISTS flats (
    id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
    floor INTEGER NOT NULL, label TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', tel TEXT NOT NULL DEFAULT '', old INTEGER NOT NULL DEFAULT 0 CHECK (old >= 0),
    since TEXT NOT NULL DEFAULT '', pre TEXT NOT NULL DEFAULT '{}', svc TEXT NOT NULL DEFAULT '[]');  -- svc: monthly services such as a store room [{name, amt, from, to}]; pre: unpaid months before the program, {month: amount}; since: the month it was added, '' for the first ones
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
    flat_id INTEGER NOT NULL REFERENCES flats(id), no INTEGER NOT NULL, amount INTEGER NOT NULL CHECK (amount > 0), day TEXT NOT NULL,
    photo TEXT, token TEXT NOT NULL, link TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, created_by INTEGER, deleted_at TEXT,
    UNIQUE (building_id, token), UNIQUE (building_id, no));
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
    category TEXT NOT NULL, amount INTEGER NOT NULL CHECK (amount > 0), day TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
    photo TEXT, token TEXT NOT NULL, created_at TEXT NOT NULL, created_by INTEGER, deleted_at TEXT, UNIQUE (building_id, token));
CREATE TABLE IF NOT EXISTS posts (  -- notices to the residents, and repair requests
    id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('notice','repair')), text TEXT NOT NULL, who TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0, day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reminders (
    flat_id INTEGER NOT NULL REFERENCES flats(id) ON DELETE CASCADE, month TEXT NOT NULL, sent_at TEXT NOT NULL, PRIMARY KEY (flat_id, month));
CREATE TABLE IF NOT EXISTS log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE, who TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS log_building ON log(building_id, id);
CREATE TABLE IF NOT EXISTS login_failures (key TEXT NOT NULL, failed_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS login_failures_key ON login_failures(key, failed_at);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
    months INTEGER NOT NULL, amount INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'waiting', created_at TEXT NOT NULL, decided_at TEXT);
CREATE TABLE IF NOT EXISTS income (  -- what RT Studio received; keeps the name after a building is deleted
    id INTEGER PRIMARY KEY AUTOINCREMENT, building_id INTEGER, building_name TEXT NOT NULL, months INTEGER, amount INTEGER NOT NULL,
    method TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', paid_on TEXT NOT NULL);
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
        # Databases made before subscriptions: their trial week counts from the day they registered.
        for table, column, kind in (("buildings", "status", "TEXT NOT NULL DEFAULT 'active'"), ("buildings", "trial", "INTEGER NOT NULL DEFAULT 1"),
                                    ("buildings", "ends_at", "TEXT NOT NULL DEFAULT ''"), ("flats", "since", "TEXT NOT NULL DEFAULT ''"),
                                    ("flats", "pre", "TEXT NOT NULL DEFAULT '{}'"), ("flats", "svc", "TEXT NOT NULL DEFAULT '[]'"), ("buildings", "photo", "TEXT")):
            if column not in {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}:
                try:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
                except sqlite3.OperationalError as error:  # another worker added it at the same moment
                    if "duplicate column" not in str(error):
                        raise
        connection.execute("UPDATE buildings SET ends_at=datetime(created_at,?) WHERE ends_at=''", (f"+{TRIAL_DAYS} days",))
        connection.commit()
    finally:
        connection.close()


# ---------- subscription ----------
def is_open(building):
    return building["status"] == "active" and parse(building["ends_at"]) > now()


def extend(connection, building_id, months):
    """Adds a paid period. What is left of the current one is kept."""
    row = connection.execute("SELECT ends_at FROM buildings WHERE id=?", (building_id,)).fetchone()
    end = stamp(add_months(max(now(), parse(row["ends_at"])), months))
    connection.execute("UPDATE buildings SET status='active',trial=0,ends_at=? WHERE id=?", (end, building_id))
    return end


def transfer_code(building_id):
    return f"LAJNA {building_id}"


def admin_of(connection, building_id):
    return connection.execute("SELECT * FROM users WHERE building_id=? AND role='admin' ORDER BY id LIMIT 1", (building_id,)).fetchone()


def delete_building(connection, building_id):
    connection.execute("DELETE FROM login_failures WHERE key IN (SELECT phone FROM users WHERE building_id=?)", (building_id,))
    connection.execute("DELETE FROM payments WHERE building_id=?", (building_id,))
    connection.execute("DELETE FROM buildings WHERE id=?", (building_id,))


# ---------- pictures ----------
def photos_size():
    return sum(f.stat().st_size for f in PHOTO_DIR.glob("*/*") if f.is_file()) if PHOTO_DIR.is_dir() else 0


def delete_photos(building_id):
    shutil.rmtree(PHOTO_DIR / str(int(building_id)), ignore_errors=True)


def room_for_photos():
    return shutil.disk_usage(DB_PATH.parent).free > DISK_RESERVE_BYTES and photos_size() < PHOTO_LIMIT_BYTES


def save_photo(building_id, raw):
    """Redraws the picture small, without the phone's hidden data (place, device). ValueError when it is not a picture."""
    from PIL import Image, ImageOps
    try:
        image = Image.open(io.BytesIO(raw))
        if image.width * image.height > 40_000_000:
            raise ValueError("too large")
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception as error:
        raise ValueError("not a picture") from error
    folder = PHOTO_DIR / str(int(building_id))
    folder.mkdir(parents=True, exist_ok=True)
    name = secrets.token_hex(16)
    image.thumbnail((1300, 2000))
    part = folder / f"{name}.part"
    image.save(part, "JPEG", quality=68, optimize=True)  # JPEG: every WhatsApp opens it
    part.rename(photo_path(building_id, name))
    return name


def photo_path(building_id, name):
    return PHOTO_DIR / str(int(building_id)) / f"{name}.jpg"


def remove_photo(building_id, name):
    if name:
        photo_path(building_id, name).unlink(missing_ok=True)


def daily_cleanup():
    """Once a day: pictures of payments and expenses deleted 30 days ago, and old login failures."""
    today = stamp()[:10]
    with db() as c:
        done = c.execute("SELECT value FROM settings WHERE key='cleanup'").fetchone()
    if done and done["value"] == today:
        return
    limit, old = stamp(now() - timedelta(days=30)), []
    with db(write=True) as c:
        c.execute("INSERT INTO settings(key,value) VALUES('cleanup',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (today,))
        for table in ("payments", "expenses"):
            old += c.execute(f"SELECT building_id,photo FROM {table} WHERE photo IS NOT NULL AND deleted_at<?", (limit,)).fetchall()
            c.execute(f"UPDATE {table} SET photo=NULL WHERE deleted_at<?", (limit,))
        c.execute("DELETE FROM login_failures WHERE failed_at<?", (stamp(now() - timedelta(days=2)),))
    for row in old:
        remove_photo(row["building_id"], row["photo"])
