import importlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from datetime import timedelta
from unittest.mock import MagicMock, patch

from PIL import Image

HEAD = {"X-DebtFlex": "1"}


def picture(size=(900, 1600)):
    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, "JPEG")
    out.seek(0)
    return out


class DebtFlexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        os.environ["DEBTFLEX_DB_PATH"] = os.path.join(cls.temp.name, "debtflex.db")
        os.environ["FLEX_DB_PATH"] = os.path.join(cls.temp.name, "flex.db")
        os.environ.setdefault("SECRET_KEY", "test-secret")
        os.environ.setdefault("MASTER_PASSWORD", "test-master")
        cls.saved = sys.modules.get("database")
        sys.modules["database"] = MagicMock()
        for name in [n for n in sys.modules if n in ("app", "mizan_app", "kids_world", "visits", "flex_agents", "flex_billing", "flex_dryclean.app") or n.startswith("debtflex")]:
            sys.modules.pop(name)
        cls.main = importlib.import_module("app")
        cls.main.superadmin_password_version = lambda: 1
        cls.m = sys.modules["debtflex.app"]
        cls.store = sys.modules["debtflex.store"]

    @classmethod
    def tearDownClass(cls):
        for name in [n for n in sys.modules if n in ("app", "mizan_app", "kids_world") or n.startswith("debtflex")]:
            sys.modules.pop(name)
        if cls.saved is not None:
            sys.modules["database"] = cls.saved
        else:
            sys.modules.pop("database", None)
        cls.temp.cleanup()

    def setUp(self):
        with self.store.db(write=True) as c:
            for table in ("shops", "income", "login_failures", "settings"):
                c.execute(f"DELETE FROM {table}")
        shutil.rmtree(self.store.PHOTO_DIR, ignore_errors=True)
        self.n = 0
        self.c = self.shop("0599000111")

    def shop(self, phone, name="سوبرماركت الحارة"):
        client = self.m.app.test_client()
        r = client.post("/register", data={"shop_name": name, "full_name": "أبو علي", "phone": phone, "cc": "970", "password": "zait2026x", "password_confirm": "zait2026x"})
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[-600:])
        return client

    def token(self):
        self.n += 1
        return f"token-number-{self.n:04d}"

    def debt(self, amount, name=None, customer=None, client=None, code=200, token=None, photo=None, **extra):
        data = {"token": token or self.token(), "amount": str(amount), **extra}
        data.update({"customer_id": customer} if customer else {"name": name})
        if photo:
            data["photo"] = (photo, "a.jpg")
        r = (client or self.c).post("/api/invoices", data=data, headers=HEAD)
        self.assertEqual(r.status_code, code, r.json)
        return r.json

    def post(self, path, data=None, client=None, code=200):
        r = (client or self.c).post("/api/" + path, json=data or {}, headers=HEAD)
        self.assertEqual(r.status_code, code, r.json)
        return r.json

    def test_debt_payment_oldest_first_and_undo(self):
        first = self.debt("44.5", "أبو محمد الدهان")
        cid = first["customer"]["id"]
        self.debt(30, customer=cid)
        self.debt("20.25", customer=cid)
        paid = self.post(f"customers/{cid}/pay", {"amount": "50", "token": self.token()})
        self.assertEqual(paid["customer"]["owe"], {"ILS": 4475})
        self.assertEqual([(i["amount"], i["paid"]) for i in paid["customer"]["open"]], [(3000, 550), (2025, 0)])
        self.assertEqual(len(paid["customer"]["settled"]), 1)
        back = self.post(f"payments/{paid['payment_id']}/undo")
        self.assertEqual((back["customer"]["owe"], len(back["customer"]["open"]), back["customer"]["payments"]), ({"ILS": 9475}, 3, []))
        self.post(f"payments/{paid['payment_id']}/undo")
        self.assertEqual(self.c.get("/api/state").json["customers"][0]["owe"], {"ILS": 9475})
        self.post(f"customers/{cid}/pay", {"amount": "94.76", "token": self.token()}, code=400)
        done = self.post(f"customers/{cid}/pay", {"amount": "94.75", "token": self.token()})
        self.assertEqual((done["customer"]["owe"], done["customer"]["open"]), ({}, []))

    def test_sent_twice_is_saved_once(self):
        a = self.debt(10, "سامي", token="same-token-1234", photo=picture())
        b = self.debt(10, "سامي", token="same-token-1234", photo=picture())
        self.assertEqual((a["invoice_id"], b["customer"]["owe"]), (b["invoice_id"], {"ILS": 1000}))
        cid = a["customer"]["id"]
        self.assertEqual(len(list(self.store.PHOTO_DIR.glob("*/*.webp"))), 2)
        for _ in range(2):
            r = self.post(f"customers/{cid}/pay", {"amount": 4, "token": "same-token-pay-1"})
        self.assertEqual(r["customer"]["owe"], {"ILS": 600})

    def test_same_name_is_one_customer(self):
        self.debt(10, "أحمد النجار")
        self.debt(5, "احمد  النجار", code=409)
        self.debt(5, "أحمد النجار الكبير")
        self.assertEqual(len(self.c.get("/api/state").json["customers"]), 2)

    def test_amounts(self):
        s = self.store
        self.assertEqual([s.units(v) for v in ("44.5", "٣٥", "0.05", "12,75", "0", "", "abc", "-5", "1.234", "1e5", "9999999999", None)],
                         [4450, 3500, 5, 1275, None, None, None, None, None, None, None, None])
        for bad in ("0", "abc", "-4"):
            self.debt(bad, "سامي", code=400)

    def test_currencies_are_never_mixed(self):
        s = self.store
        self.assertEqual([s.units("12.750", "JOD"), s.units("0.5", "KWD"), s.units("1.234", "USD"), s.units("2500000", "SYP")], [12750, 500, None, 250000000])
        self.assertEqual([s.money(12750, "JOD"), s.money(12755, "JOD"), s.money(5000, "KWD"), s.money(4450)], ["12.75 د.أ", "12.755 د.أ", "5 د.ك", "44.50 ₪"])
        add = lambda amount, cur, cid, code=200: self.post_form(amount, cur, cid, code)
        cid = self.debt(100, "سامي")["customer"]["id"]
        add("12.750", "JOD", cid)
        owe = add("20", "USD", cid)["customer"]["owe"]
        self.assertEqual(owe, {"ILS": 10000, "JOD": 12750, "USD": 2000})
        add("5", "EUR", cid, 400)
        add("5.125", "ILS", cid, 400)
        # A dinar payment goes off the dinar debt only
        paid = self.post(f"customers/{cid}/pay", {"amount": "2.75", "currency": "JOD", "token": self.token()})
        self.assertEqual(paid["customer"]["owe"], {"ILS": 10000, "JOD": 10000, "USD": 2000})
        self.post(f"customers/{cid}/pay", {"amount": "11", "currency": "JOD", "token": self.token()}, code=400)
        # Dinars received for a shekel debt: both numbers are the shop's own
        self.post(f"customers/{cid}/pay", {"amount": "50", "currency": "ILS", "got_currency": "JOD", "token": self.token()}, code=400)
        cross = self.post(f"customers/{cid}/pay", {"amount": "50", "currency": "ILS", "got_amount": "10", "got_currency": "JOD", "token": self.token()})
        self.assertEqual(cross["customer"]["owe"], {"ILS": 5000, "JOD": 10000, "USD": 2000})
        last = next(p for p in cross["customer"]["payments"] if p["id"] == cross["payment_id"])
        self.assertEqual((last["amount"], last["cur"], last["got"], last["got_cur"]), (5000, "ILS", 10000, "JOD"))
        self.assertEqual(self.post(f"payments/{cross['payment_id']}/undo")["customer"]["owe"], {"ILS": 10000, "JOD": 10000, "USD": 2000})
        from openpyxl import load_workbook
        rows = list(load_workbook(io.BytesIO(self.c.get("/export.xlsx").data))["الديون"].iter_rows(min_row=2, values_only=True))
        self.assertIn(("سامي", None, 1, 10, "دينار أردني"), [tuple(v or None for v in r) for r in rows])
        self.assertEqual(sum(r[0] == "المجموع" for r in rows), 3)
        self.assertIn("100 ₪ و 10 د.أ و 20 $", self.c.get("/subscription").get_data(as_text=True))
        # The invoice's currency may be corrected until something was paid on it
        state = self.c.get(f"/api/customers/{cid}").json
        state = state.get("customer", state)
        ids = {i["cur"]: i["id"] for i in state["open"]}
        self.post(f"invoices/{ids['JOD']}", {"amount": "15", "currency": "USD"}, code=400)
        self.assertEqual(self.post(f"invoices/{ids['USD']}", {"amount": "20", "currency": "KWD"})["customer"]["owe"], {"ILS": 10000, "JOD": 10000, "KWD": 20000})

    def post_form(self, amount, currency, cid, code):
        r = self.c.post("/api/invoices", data={"amount": amount, "currency": currency, "customer_id": cid, "token": self.token()}, headers=HEAD)
        self.assertEqual(r.status_code, code, r.json)
        return r.json

    def test_shop_currency(self):
        self.c.post("/settings/shop", data={"shop_name": "بقالة", "currency": "JOD"})
        self.assertEqual(self.c.get("/api/state").json["cur"], "JOD")
        self.assertEqual(self.debt("3.5", "سامي")["customer"]["owe"], {"JOD": 3500})
        self.c.post("/settings/shop", data={"shop_name": "بقالة", "currency": "ILS"})
        self.assertEqual(self.c.get("/api/state").json["customers"][0]["owe"], {"JOD": 3500})

    def test_database_from_before_currencies(self):
        import sqlite3
        cid = self.debt(10, "سامي")["customer"]["id"]
        with sqlite3.connect(os.environ["DEBTFLEX_DB_PATH"]) as c:
            for table, column in (("shops", "currency"), ("invoices", "currency"), ("payments", "currency"), ("payments", "got_amount"), ("payments", "got_currency")):
                c.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        self.store.init_db()
        self.store.init_db()
        self.assertEqual(self.c.get("/api/state").json["customers"][0]["owe"], {"ILS": 1000})
        self.assertEqual(self.post(f"customers/{cid}/pay", {"amount": "4", "token": self.token()})["customer"]["owe"], {"ILS": 600})

    def test_phones(self):
        s = self.store
        self.assertEqual([s.customer_tel(*v) for v in (("0599000111", "970"), ("0529000111", "972"), ("+972 52-900-0111", "970"), ("٠٥٦٩٠٠٠١١١", ""), ("+962790000111", ""), ("", ""), ("12345", ""), ("+97012", ""))],
                         ["970599000111", "972529000111", "972529000111", "970569000111", "962790000111", "", None, None])
        r = self.debt(5, "سامي", tel="123")
        self.assertIn("رقم الجوال", r["note"])
        self.assertEqual(r["customer"]["tel"], "")

    def test_shops_never_see_each_other(self):
        mine = self.debt(10, "سامي", photo=picture())
        cid, iid = mine["customer"]["id"], mine["invoice_id"]
        pay = self.post(f"customers/{cid}/pay", {"amount": 1, "token": self.token()})["payment_id"]
        other = self.shop("0569000222", "محل ثاني")
        self.assertEqual(other.get("/api/state").json["customers"], [])
        for path in (f"/api/customers/{cid}", f"/photo/{iid}"):
            self.assertEqual(other.get(path).status_code, 404)
        self.debt(5, customer=cid, client=other, code=404)
        for path in (f"customers/{cid}", f"customers/{cid}/delete", f"customers/{cid}/pay", f"invoices/{iid}/delete", f"payments/{pay}/undo"):
            self.post(path, {"amount": 1, "token": self.token(), "name": "س"}, client=other, code=404)
        self.post(f"invoices/{iid}", {"amount": 3}, client=other, code=404)
        self.assertEqual(self.m.app.test_client().get(f"/photo/{iid}").status_code, 302)
        self.assertEqual(self.m.app.test_client().get("/api/state").status_code, 401)

    def test_expired_keeps_reading_and_payments_but_not_new_debts(self):
        cid = self.debt(10, "سامي")["customer"]["id"]
        with self.store.db(write=True) as c:
            c.execute("UPDATE shops SET ends_at='2020-01-01 00:00:00'")
        self.debt(5, customer=cid, code=402)
        self.assertEqual(self.c.get("/api/state").json["sub"]["open"], False)
        self.assertEqual(self.post(f"customers/{cid}/pay", {"amount": 4, "token": self.token()})["customer"]["owe"], {"ILS": 600})
        for page in ("/", "/subscription", "/settings", "/export.xlsx"):
            self.assertEqual(self.c.get(page).status_code, 200, page)

    def test_photo_is_small_clean_and_deleted_30_days_after_payment(self):
        big = Image.new("RGB", (2400, 3200), "white")
        exif = Image.Exif()
        exif[0x010F] = "SecretPhone"
        raw = io.BytesIO()
        big.save(raw, "JPEG", exif=exif)
        raw.seek(0)
        r = self.debt(10, "سامي", photo=raw)
        self.debt(10, customer=r["customer"]["id"], photo=picture())
        got = self.c.get(f"/photo/{r['invoice_id']}")
        self.assertEqual((got.status_code, got.mimetype), (200, "image/webp"))
        self.assertNotIn(b"SecretPhone", got.data)
        self.assertLessEqual(max(Image.open(io.BytesIO(got.data)).size), 2600)
        self.post(f"customers/{r['customer']['id']}/pay", {"amount": 10, "token": self.token()})
        self.store.daily_cleanup()
        self.assertEqual(self.c.get(f"/photo/{r['invoice_id']}").status_code, 200)
        later = self.store.now() + timedelta(days=31)
        with patch.object(self.store, "now", lambda: later):
            self.assertEqual(self.store.daily_cleanup(), 1)
            self.assertEqual(self.store.daily_cleanup(), 0)
        self.assertEqual(self.c.get(f"/photo/{r['invoice_id']}").status_code, 404)
        info = self.c.get(f"/api/customers/{r['customer']['id']}").json["customer"]
        self.assertEqual((info["settled"][0]["photo"], info["open"][0]["photo"]), (False, True))

    def test_not_a_picture_and_full_disk(self):
        self.debt(10, "سامي", photo=io.BytesIO(b"<script>"), code=400)
        self.assertEqual(self.c.get("/api/state").json["customers"], [])
        with patch.object(self.store, "room_for_photos", lambda: False):
            r = self.debt(10, "سامي", photo=picture())
        self.assertIn("بدون الصورة", r["note"])
        self.assertFalse(r["customer"]["open"][0]["photo"])

    def staff(self, allowed):
        data = {"full_name": "عامل", "phone": "0569000333"}
        if allowed:
            data["can_pay"] = "1"
        self.c.post("/settings/staff", data=data)
        with self.c.session_transaction() as s:
            password = s["fresh_staff"]["password"]
        client = self.m.app.test_client()
        self.assertEqual(client.post("/login", data={"phone": "0569000333", "password": password}).status_code, 302)
        return client

    def test_staff_permissions(self):
        old = self.debt(10, "سامي")
        cid = old["customer"]["id"]
        worker = self.staff(False)
        self.assertEqual(worker.get("/settings").status_code, 302)
        self.assertEqual(worker.get("/export.xlsx").status_code, 302)
        mine = self.debt(7, customer=cid, client=worker)
        self.post(f"customers/{cid}/pay", {"amount": 1, "token": self.token()}, client=worker, code=403)
        self.post(f"invoices/{old['invoice_id']}/delete", client=worker, code=403)
        self.post(f"invoices/{mine['invoice_id']}/delete", client=worker)
        with self.store.db() as c:
            wid = c.execute("SELECT id FROM users WHERE role='staff'").fetchone()[0]
        self.c.post(f"/settings/staff/{wid}/allow")
        self.post(f"customers/{cid}/pay", {"amount": 1, "token": self.token()}, client=worker)
        self.c.post(f"/settings/staff/{wid}/delete")
        self.assertEqual(worker.get("/api/state").status_code, 401)

    def test_edit_delete_restore(self):
        r = self.debt(10, "سامي")
        cid, iid = r["customer"]["id"], r["invoice_id"]
        self.assertEqual(self.post(f"invoices/{iid}", {"amount": "12.5"})["customer"]["owe"], {"ILS": 1250})
        self.assertEqual(self.post(f"invoices/{iid}/delete")["customer"]["owe"], {})
        self.assertEqual(self.post(f"invoices/{iid}/restore")["customer"]["owe"], {"ILS": 1250})
        self.post(f"customers/{cid}/pay", {"amount": 5, "token": self.token()})
        self.post(f"invoices/{iid}/delete", code=400)
        self.post(f"invoices/{iid}", {"amount": 5}, code=400)
        self.post(f"customers/{cid}/delete", code=400)
        self.post(f"customers/{cid}/pay", {"amount": "7.5", "token": self.token()})
        self.post(f"customers/{cid}/delete")
        self.assertEqual(self.c.get("/api/state").json["customers"], [])

    def test_safety(self):
        self.assertEqual(self.c.post("/api/invoices", data={"amount": 1}).status_code, 403)
        self.assertEqual(self.c.post("/settings/shop", data={"shop_name": "x"}, headers={"Origin": "https://evil.example"}).status_code, 403)
        client = self.m.app.test_client()
        for _ in range(8):
            self.assertEqual(client.post("/login", data={"phone": "0599000111", "password": "wrong"}).status_code, 401)
        self.assertIn("محاولات", client.post("/login", data={"phone": "0599000111", "password": "zait2026x"}).get_data(as_text=True))
        for bad in ("12345678", "11111111", "short", "599000111"):
            r = client.post("/register", data={"shop_name": "م", "full_name": "ع", "phone": "0599000111", "password": bad, "password_confirm": bad})
            self.assertEqual(r.status_code, 400, bad)
        self.debt(5, "=HYPERLINK(1)")
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(self.c.get("/export.xlsx").data))
        self.assertEqual(book["الديون"]["A2"].value, "'=HYPERLINK(1)")

    def admin(self):
        client = self.main.app.test_client()
        with client.session_transaction() as s:
            s.update(is_superadmin=True, superadmin_csrf="t", superadmin_session_version=1)
        return client

    def test_subscription_from_claim_to_active(self):
        self.assertIn("280 شيقل", self.c.get("/subscription").get_data(as_text=True))
        self.assertEqual(self.c.get("/subscription/pay?months=6").status_code, 200)
        self.assertEqual(self.c.get("/subscription/pay?months=5").status_code, 302)
        for _ in range(2):
            self.c.post("/subscription/claim", data={"months": 6})
        self.assertIn("بانتظار تأكيد", self.c.get("/subscription").get_data(as_text=True))
        with self.store.db() as c:
            claims = c.execute("SELECT * FROM claims").fetchall()
            before = c.execute("SELECT * FROM shops").fetchone()
        self.assertEqual((len(claims), claims[0]["amount"], before["trial"]), (1, 150, 1))
        self.assertEqual(self.main.app.test_client().post(f"/superadmin/debtflex/claims/{claims[0]['id']}/confirm").status_code, 403)
        admin = self.admin()
        self.assertEqual(admin.post(f"/superadmin/debtflex/claims/{claims[0]['id']}/confirm").status_code, 403)
        for _ in range(2):
            admin.post(f"/superadmin/debtflex/claims/{claims[0]['id']}/confirm", data={"_csrf_token": "t"})
        with self.store.db() as c:
            shop, income = c.execute("SELECT * FROM shops").fetchone(), c.execute("SELECT * FROM income").fetchall()
        self.assertEqual(shop["ends_at"], self.store.stamp(self.store.add_months(self.store.parse(before["ends_at"]), 6)))
        self.assertEqual((shop["trial"], [(r["amount"], r["months"]) for r in income]), (0, [(150, 6)]))

    def test_admin_panel(self):
        admin = self.admin()
        ctx = admin.post("/superadmin/debtflex/shops", data={"_csrf_token": "t", "shop_name": "بقالة", "full_name": "علي", "phone": "0569000999", "cc": "970", "days": "30"})
        self.assertEqual(ctx.status_code, 302)
        with admin.session_transaction() as s:
            text = s["debtflex_message"]["text"]
        password = text.split("كلمة المرور: ")[1].split("\n")[0]
        client = self.m.app.test_client()
        self.assertEqual(client.post("/login", data={"phone": "0569000999", "password": password}).headers["Location"], "/")
        self.debt(12, "سامي", client=client, photo=picture())
        with self.store.db() as c:
            sid = c.execute("SELECT id FROM shops WHERE name='بقالة'").fetchone()[0]
        with self.main.app.test_request_context():
            from flask import session
            session["is_superadmin"] = True
            data = self.main.debtflex_admin.superadmin_context()
        self.assertEqual({(s["name"], s["state"], s["invoices"]) for s in data["df_shops"]}, {("بقالة", "trial", 1), ("سوبرماركت الحارة", "trial", 0)})
        go = lambda action, **d: self.assertEqual(admin.post(f"/superadmin/debtflex/shops/{sid}/{action}", data={"_csrf_token": "t", **d}).status_code, 302)
        go("suspend")
        self.debt(5, "س", client=client, code=402)
        go("activate", months="1", paid="1", method="نقدي")
        self.debt(5, "س", client=client)
        go("password")
        self.assertEqual(client.get("/api/state").status_code, 401)
        self.assertTrue((self.store.PHOTO_DIR / str(sid)).is_dir())
        go("delete")
        self.assertFalse((self.store.PHOTO_DIR / str(sid)).exists())
        with self.store.db() as c:
            self.assertEqual([r["amount"] for r in c.execute("SELECT amount FROM income")], [30])

    def test_months(self):
        s = self.store
        from datetime import datetime
        self.assertEqual(s.add_months(datetime(2027, 1, 31), 1).date().isoformat(), "2027-02-28")
        self.assertEqual(s.add_months(datetime(2026, 12, 28), 12).date().isoformat(), "2027-12-28")

    def test_site_pages(self):
        client = self.main.app.test_client()
        self.assertIn("/debtflex/register", client.get("/").get_data(as_text=True))
        self.assertIn("30 شيقل", client.get("/products/debtflex").get_data(as_text=True))
        self.assertIn("30 ILS", client.get("/en/products/debtflex").get_data(as_text=True))
        self.assertEqual(client.get("/debtflex/manifest.webmanifest").json["scope"], "/debtflex/")
        self.assertEqual(client.get("/debtflex/").headers["Location"], "/debtflex/login")
        self.assertEqual(client.get("/debtflex/static/debtflex.db").status_code, 404)
        self.assertEqual(client.get("/flex/login").status_code, 200)


if __name__ == "__main__":
    unittest.main()
