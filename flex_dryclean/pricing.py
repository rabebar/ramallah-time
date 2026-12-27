"""FLEX prices and how laundries pay RT Studio. Used by FLEX itself and by RT Studio's admin panel.

Laundries in Palestine pay round shekel prices, by instant transfer (iBURAQ) to RT Studio's account.
Everywhere else the prices are in US dollars and the payment is arranged on WhatsApp.
"""
import re
import sqlite3
from datetime import datetime, timedelta

PRICES = {"ILS": {"setup": 200.0, 3: 150.0, 6: 280.0, 12: 500.0},
          "USD": {"setup": 61.0, 3: 46.0, 6: 91.0, 12: 152.0}}
MONTHS = (3, 6, 12)
WHATSAPP = "970592776784"

TABLES = """
CREATE TABLE IF NOT EXISTS rt_payment_details (
    id INTEGER PRIMARY KEY CHECK (id=1),
    holder TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    iban TEXT NOT NULL DEFAULT '',
    qr BLOB,
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS flex_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id INTEGER NOT NULL,
    months INTEGER NOT NULL,
    setup INTEGER NOT NULL DEFAULT 0,
    amount REAL NOT NULL,
    currency TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',
    created_at TEXT NOT NULL,
    decided_at TEXT
);
"""


def plan_name(months):
    return {3: "3 شهور", 6: "6 شهور", 12: "سنة كاملة"}.get(months, f"{months} شهر")


def pay_currency(business_currency, owner_phone):
    """Shekels for laundries in Palestine, dollars for the rest."""
    return "ILS" if business_currency == "ILS" and str(owner_phone or "").startswith(("+970", "+972")) else "USD"


def show(amount, currency, word=False):
    number = f"{float(amount or 0):,.2f}".removesuffix(".00")
    return f"{number} {'شيقل' if word else '₪'}" if currency == "ILS" else f"{number}$"


def mix(totals):
    """{'USD': 61, 'ILS': 350} -> 350 ₪ + 61$ : two currencies are never added into one number."""
    parts = [show(totals[c], c) for c in ("ILS", "USD") if totals.get(c)]
    return " + ".join(parts) or "0"


def setup_recorded(connection, business_id):
    for query in ("SELECT 1 FROM flex_payments WHERE business_id=? AND kind='setup'",
                  "SELECT 1 FROM agent_commissions WHERE business_id=? AND description LIKE 'مغسلة جديدة%'"):
        try:
            if connection.execute(query, (business_id,)).fetchone():
                return True
        except sqlite3.OperationalError:  # FLEX running on its own, without RT Studio's accounts
            pass
    return False


def quote(connection, business_id):
    """What this laundry pays: currency, whether the one-time setup fee is still owed, and the three plans."""
    row = connection.execute(
        """SELECT b.currency,b.setup_paid,(SELECT phone FROM users u WHERE u.business_id=b.id AND u.role='owner' ORDER BY u.id LIMIT 1) phone
           FROM businesses b WHERE b.id=?""", (business_id,)).fetchone()
    currency = pay_currency(row["currency"], row["phone"])
    prices = PRICES[currency]
    owes = not row["setup_paid"] and not setup_recorded(connection, business_id)
    return {"currency": currency, "setup": prices["setup"] if owes else 0,
            "plans": [{"months": m, "name": plan_name(m), "price": prices[m], "total": prices[m] + (prices["setup"] if owes else 0)} for m in MONTHS]}


def payment_details(connection):
    row = connection.execute("SELECT holder,phone,iban,qr IS NOT NULL has_qr,updated_at FROM rt_payment_details WHERE id=1").fetchone()
    return dict(row) if row and row["holder"] and (row["phone"] or row["iban"]) else None


def transfer_code(business_id):
    return f"FLEX {business_id}"


def extend(connection, business_id, months):
    """Turns the laundry on; what is left of the current period is kept."""
    base = datetime.now()
    row = connection.execute("SELECT subscription_end FROM businesses WHERE id=?", (business_id,)).fetchone()
    try:
        base = max(base, datetime.fromisoformat(row["subscription_end"] or ""))
    except ValueError:
        pass
    end = (base + timedelta(days=months * 30)).isoformat(timespec="minutes")
    connection.execute("UPDATE businesses SET subscription_status='active',subscription_end=?,setup_paid=1 WHERE id=?", (end, business_id))
    return end


def clean_iban(raw):
    """A valid Palestinian IBAN without spaces, or None. Its own check digits catch a mistyped number."""
    iban = re.sub(r"\s", "", raw or "").upper()
    if not re.fullmatch(r"PS\d{2}[A-Z]{4}[A-Z0-9]{21}", iban):
        return None
    return iban if int("".join(str(int(c, 36)) for c in iban[4:] + iban[:4])) % 97 == 1 else None


def spaced(iban):
    return " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))
