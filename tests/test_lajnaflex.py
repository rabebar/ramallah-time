import importlib
import io
import os
import re
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

from PIL import Image

HEAD = {"X-LajnaFlex": "1"}


def picture():
    out = io.BytesIO()
    Image.new("RGB", (900, 1600), "white").save(out, "JPEG")
    out.seek(0)
    return out


class LajnaFlexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        os.environ["LAJNAFLEX_DB_PATH"] = os.path.join(cls.temp.name, "lajnaflex.db")
        os.environ.setdefault("DEBTFLEX_DB_PATH", os.path.join(cls.temp.name, "debtflex.db"))
        os.environ.setdefault("FLEX_DB_PATH", os.path.join(cls.temp.name, "flex.db"))
        os.environ.setdefault("SECRET_KEY", "test-secret")
        os.environ.setdefault("MASTER_PASSWORD", "test-master")
        cls.saved = sys.modules.get("database")
        sys.modules["database"] = MagicMock()
        cls.forget()
        cls.main = importlib.import_module("app")
        cls.main.superadmin_password_version = lambda: 1
        cls.m, cls.store = sys.modules["lajnaflex.app"], sys.modules["lajnaflex.store"]

    @staticmethod
    def forget():
        for name in [n for n in sys.modules if n in ("app", "mizan_app", "kids_world", "visits", "flex_agents", "flex_billing", "flex_dryclean.app") or n.startswith(("lajnaflex", "debtflex"))]:
            sys.modules.pop(name)

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("LAJNAFLEX_DB_PATH")
        cls.forget()
        if cls.saved is not None:
            sys.modules["database"] = cls.saved
        else:
            sys.modules.pop("database", None)
        cls.temp.cleanup()

    def setUp(self):
        with self.store.db(write=True) as c:
            for table in ("reminders", "payments", "flats", "buildings", "login_failures", "income"):
                c.execute(f"DELETE FROM {table}")
        self.n = 0
        self.c = self.building("0599000111")
        self.s = self.api(self.c, "setup", {"floors": [2, 2, 3, 3, 3, 3, 2], "fee": "50", "open": "٤٠٠"})["state"]
        self.flat = self.s["flats"][0]["id"]

    def building(self, phone, name="عمارة الزيتون"):
        client = self.m.app.test_client()
        r = client.post("/register", data={"building": name, "full_name": "أبو آدم", "phone": phone, "cc": "972", "password": "zait2026x", "password_confirm": "zait2026x"})
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True))
        return client

    def api(self, client, path, data=None, code=200):
        r = client.post("/api/" + path, json=data or {}, headers=HEAD) if data is not None else client.get("/api/" + path)
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def form(self, client, path, code=200, **data):
        self.n += 1
        data = {"token": f"token-number-{self.n}", "day": self.store.stamp()[:10], **data}
        r = client.post("/api/" + path, data=data, headers=HEAD, content_type="multipart/form-data")
        self.assertEqual(r.status_code, code, r.get_data(as_text=True))
        return r.get_json()

    def viewer(self, phone="0599000222"):
        fresh = self.api(self.c, "users", {"name": "أبو سامي", "phone": phone})["fresh"]
        client = self.m.app.test_client()
        self.assertEqual(client.post("/login", data={"phone": phone, "password": fresh["password"]}).status_code, 302)
        return client

    def test_setup(self):
        self.assertEqual([len([f for f in self.s["flats"] if f["f"] == n]) for n in range(1, 8)], [2, 2, 3, 3, 3, 3, 2])
        self.assertEqual((self.s["b"]["open"], self.s["fees"][0]["amt"]), (40000, 5000))
        self.api(self.c, "setup", {"floors": [1], "fee": 1, "open": 0}, 400)

    def test_viewers_only_read_and_are_two_at_most(self):
        viewer = self.viewer()
        self.assertFalse(self.api(viewer, "state")["state"]["me"]["admin"])
        self.assertEqual(len(self.api(viewer, "log")["log"]), 2)
        rules = {r.rule for r in self.m.app.url_map.iter_rules() if "POST" in r.methods and r.rule.startswith("/api/")} - {"/api/password"}
        self.assertGreater(len(rules), 10)
        for rule in rules:
            path = re.sub(r"<int:\w+>", "1", rule)
            path = re.sub(r"<any\((\w+)[^>]*>", r"\1", path)
            self.assertEqual(viewer.post(path, json={}, headers=HEAD).status_code, 403, path)
        self.viewer("0599000333")
        self.api(self.c, "users", {"name": "ثالث", "phone": "0599000444"}, 400)
        user = next(u for u in self.api(self.c, "state")["state"]["users"] if u["phone"] == "599000222")
        self.api(self.c, f"users/{user['id']}/delete", {})
        self.api(viewer, "state", code=401)

    def test_payment_receipt_and_photo(self):
        r = self.form(self.c, "payments", flat=self.flat, amount="75.5", photo=(picture(), "p.jpg"))
        pay = r["state"]["pays"][0]
        self.assertEqual((pay["no"], pay["amt"], pay["photo"]), (1, 7550, 1))
        anyone = self.m.app.test_client()
        page = anyone.get("/r/" + pay["link"])
        self.assertIn("75.50", page.get_data(as_text=True))
        self.assertEqual(anyone.get(f"/r/{pay['link']}/photo.jpg").mimetype, "image/jpeg")
        self.assertEqual(anyone.get("/r/not-a-real-link").status_code, 404)
        self.assertEqual(anyone.get(f"/photo/payments/{pay['id']}").status_code, 302)
        self.assertEqual(self.api(self.c, f"payments/{pay['id']}/delete", {})["state"]["pays"], [])
        self.assertIn("أُلغي", anyone.get("/r/" + pay["link"]).get_data(as_text=True))
        self.assertEqual(anyone.get(f"/r/{pay['link']}/photo.jpg").status_code, 404)
        self.assertEqual(len(self.api(self.c, f"payments/{pay['id']}/restore", {})["state"]["pays"]), 1)

    def test_same_payment_sent_twice_is_saved_once(self):
        for _ in range(2):
            r = self.form(self.c, "payments", flat=self.flat, amount=50, token="same-token-1234")
        self.assertEqual(len(r["state"]["pays"]), 1)
        self.assertEqual(self.form(self.c, "payments", flat=self.flat, amount=50)["state"]["pays"][1]["no"], 2)

    def test_bad_values(self):
        self.form(self.c, "payments", 400, flat=self.flat, amount="0")
        self.form(self.c, "payments", 400, flat=self.flat, amount="50", day="2999-01-01")
        self.form(self.c, "payments", 400, flat=self.flat, amount="50", photo=(io.BytesIO(b"nope"), "p.jpg"))
        self.form(self.c, "expenses", 400, category="غيره", amount="50")

    def test_buildings_are_separate(self):
        pay = self.form(self.c, "payments", flat=self.flat, amount=50, photo=(picture(), "p.jpg"))["id"]
        other = self.building("0599000999", "عمارة ثانية")
        self.assertEqual(self.api(other, "state")["state"]["pays"], [])
        self.form(other, "payments", 404, flat=self.flat, amount=50)
        self.api(other, f"payments/{pay}/delete", {}, 404)
        self.api(other, f"flats/{self.flat}", {"label": "1", "name": "x"}, 404)
        self.api(other, f"reminders/{self.flat}/sent", {}, 404)
        self.assertEqual(other.get(f"/photo/payments/{pay}").status_code, 404)

    def test_expense_fee_and_log(self):
        row = self.form(self.c, "expenses", category="نظافة", amount=200, note="تنظيف الدرج")["state"]["exps"][0]
        row = self.form(self.c, "expenses", id=row["id"], category="مصعد", amount=180)["state"]["exps"][0]
        self.assertEqual((row["cat"], row["amt"]), ("مصعد", 18000))
        b = {"name": "عمارة الزيتون", "fee": "60", "open": "400", "cc": "970"}
        self.api(self.c, f"flats/{self.flat}", {"label": "101", "name": "أبو خليل", "tel": "0599123456", "old": "100"})
        s = self.api(self.c, "building", b)["state"]
        self.assertEqual((s["fees"][-1]["amt"], s["flats"][0]["tel"], s["flats"][0]["old"]), (6000, "972599123456", 10000))  # the flat keeps its own prefix
        flat = {"label": "101", "tel": "0599123456", "old": "0", "cc": "970"}
        self.assertEqual(self.api(self.c, f"flats/{self.flat}", flat)["state"]["flats"][0]["tel"], "970599123456")
        link = self.api(self.c, "users", {"name": "س", "phone": "0599000777", "cc": "970"})["fresh"]["link"]
        self.assertIn("wa.me/970", link)
        self.assertIn("login%3Finstall%3D1", link)
        log = " ".join(r["text"] for r in self.api(self.c, "log")["log"])
        for text in ("مصروف نظافة", "من 50 ₪ إلى 60 ₪", "المبلغ السابق"):
            self.assertIn(text, log)

    def test_changing_floors_and_flats(self):
        b = {"name": "عمارة السلام", "fee": "50", "open": "400"}
        last = self.s["flats"][-1]["id"]
        s = self.api(self.c, "building", {**b, "add": {"1": 1, "8": 2}, "remove": [last]})["state"]
        count = lambda s, n: [f["n"] for f in s["flats"] if f["f"] == n]
        self.assertEqual((count(s, 1), count(s, 7), count(s, 8)), (["1", "2", "18"], ["17"], ["19", "20"]))
        self.assertEqual((s["flats"][0]["since"], s["flats"][-1]["since"]), ("", self.store.stamp()[:7]))
        self.form(self.c, "payments", flat=self.flat, amount=50)
        self.assertIn("دفعات", self.api(self.c, "building", {**b, "fee": "90", "remove": [s["flats"][2]["id"], self.flat]}, 400)["error"])
        after = self.api(self.c, "state")["state"]
        self.assertEqual((len(after["flats"]), after["fees"][-1]["amt"]), (20, 5000))  # all or nothing
        other = self.building("0599000999", "عمارة ثانية")
        self.api(other, "building", {**b, "remove": [self.flat]}, 404)
        self.api(self.c, "building", {**b, "add": {"41": 1}}, 400)

    def test_unpaid_months_before_the_program(self):
        flat = {"label": "1", "name": "أبو خليل", "tel": "", "old": "0"}
        pre = {"2025-12": "40", "2026-10": "50"}
        row = self.api(self.c, f"flats/{self.flat}", {**flat, "pre": pre})["state"]["flats"][0]
        self.assertEqual(row["pre"], {"2025-12": 4000, "2026-10": 5000})
        self.assertEqual(self.api(self.c, f"flats/{self.flat}", flat)["state"]["flats"][0]["pre"], row["pre"])  # an older open page changes nothing
        for bad in ({self.store.stamp()[:7]: "50"}, {"2026-13": "50"}, {"2026-10": "x"}, [1]):
            self.api(self.c, f"flats/{self.flat}", {**flat, "pre": bad}, 400)
        s = self.api(self.c, "state")["state"]
        self.assertEqual((s["b"]["open"], s["pays"]), (40000, []))  # the fund does not change

    def test_monthly_services(self):
        flat = {"label": "1", "name": "أبو خليل", "tel": "", "old": "0"}
        row = {"name": "إيجار مخزن", "amt": "٩٠", "from": "2026-11", "to": ""}
        send = lambda svc, code=200: self.api(self.c, f"flats/{self.flat}", {**flat, "svc": svc}, code)
        self.assertEqual(send([row])["state"]["flats"][0]["svc"], [{**row, "amt": 9000}])
        self.assertEqual(len(self.api(self.c, f"flats/{self.flat}", flat)["state"]["flats"][0]["svc"]), 1)  # an older open page changes nothing
        for bad in ([{**row, "name": ""}], [{**row, "amt": "0"}], [{**row, "to": "2026-10"}], [{**row, "from": "x"}], ["x"], [row] * 6, {}):
            send(bad, 400)
        self.assertIn("إيجار مخزن 90 ₪", " ".join(r["text"] for r in self.api(self.c, "log")["log"]))

    def test_building_photo(self):
        r = self.form(self.c, "building/photo", photo=(picture(), "p.jpg"))
        self.assertEqual(len(r["state"]["b"]["photo"]), 8)
        self.assertEqual(self.c.get("/photo/building").mimetype, "image/jpeg")
        self.assertEqual(self.building("0599000999").get("/photo/building").status_code, 404)
        self.assertEqual(self.api(self.c, "building/photo/delete", {})["state"]["b"]["photo"], "")

    def test_next_flat_starts_on_the_last_prefix(self):
        self.assertEqual(self.s["b"]["cc"], "972")
        s = self.api(self.c, f"flats/{self.flat}", {"label": "1", "tel": "599123456", "old": "0", "cc": "970"})["state"]
        self.assertEqual((s["flats"][0]["tel"], s["b"]["cc"]), ("970599123456", "970"))

    def test_reminders_and_csrf(self):
        self.assertIn(str(self.flat), self.api(self.c, f"reminders/{self.flat}/sent", {})["state"]["sent"])
        self.assertEqual(self.c.post("/api/posts", json={"kind": "notice", "text": "x"}).status_code, 403)
        self.assertEqual(self.c.post("/api/posts", json={}, headers={**HEAD, "Origin": "https://evil.example"}).status_code, 403)

    def test_password_change(self):
        viewer = self.viewer()
        self.api(viewer, "password", {"current": "wrong", "new": "jabal77kk", "again": "jabal77kk"}, 400)
        self.api(self.c, "password", {"current": "zait2026x", "new": "jabal77kk", "again": "jabal77kk"})
        self.api(self.c, "state")

    def end(self, text="2020-01-01 00:00:00"):
        with self.store.db(write=True) as c:
            c.execute("UPDATE buildings SET ends_at=?", (text,))

    def admin(self):
        client = self.main.app.test_client()
        with client.session_transaction() as s:
            s.update(is_superadmin=True, superadmin_csrf="t", superadmin_session_version=1)
        return client

    def panel(self):
        with self.main.app.test_request_context():
            from flask import render_template, session
            session["is_superadmin"] = True
            data = self.main.lajnaflex_admin.superadmin_context()
            return data, render_template("_superadmin_lajnaflex.html", admin_csrf_token="t", **data)

    def test_trial_is_one_week_then_reading_only(self):
        sub = self.s["sub"]
        self.assertEqual((sub["open"], sub["trial"], sub["days"]), (True, True, 7))
        self.end()
        self.form(self.c, "payments", 402, flat=self.flat, amount=50)
        self.assertFalse(self.api(self.c, "state")["state"]["sub"]["open"])
        self.assertEqual(self.c.get("/subscription").status_code, 200)
        self.api(self.c, "password", {"current": "zait2026x", "new": "jabal77kk", "again": "jabal77kk"})

    def test_claim_to_active(self):
        self.assertIn("120 شيقل", self.c.get("/subscription").get_data(as_text=True))
        self.assertEqual(self.c.get("/subscription/pay?months=12").status_code, 200)
        self.assertEqual(self.viewer().get("/subscription/pay?months=12").status_code, 302)
        self.end()
        for _ in range(2):
            self.c.post("/subscription/claim", data={"months": 12})
        data, html = self.panel()
        self.assertEqual([(c["amount"], c["plan"]) for c in data["lj_claims"]], [(120, "سنة كاملة")])
        self.assertIn("عمارة الزيتون", html)
        path = f"/superadmin/lajnaflex/claims/{data['lj_claims'][0]['id']}/confirm"
        self.assertEqual(self.main.app.test_client().post(path).status_code, 403)
        for _ in range(2):
            self.admin().post(path, data={"_csrf_token": "t"})
        data, _ = self.panel()
        self.assertEqual((data["lj_total"], data["lj_shops"][0]["state"], data["lj_claims"]), (120, "active", []))
        self.form(self.c, "payments", flat=self.flat, amount=50)

    def test_panel_actions(self):
        admin = self.admin()
        admin.post("/superadmin/lajnaflex/shops", data={"_csrf_token": "t", "shop_name": "عمارة السلام", "full_name": "علي", "phone": "0569000999", "cc": "970", "days": "7"})
        with admin.session_transaction() as s:
            password = s["lajnaflex_message"]["text"].split("كلمة المرور: ")[1].split("\n")[0]
        client = self.m.app.test_client()
        self.assertEqual(client.post("/login", data={"phone": "0569000999", "password": password}).headers["Location"], "/")
        flat = self.api(client, "setup", {"floors": [1], "fee": 30, "open": 0})["state"]["flats"][0]["id"]
        self.form(client, "payments", flat=flat, amount=30, photo=(picture(), "p.jpg"))
        shop = self.panel()[0]["lj_shops"][0]
        self.assertEqual((shop["name"], shop["flats"], shop["payments"], shop["state"]), ("عمارة السلام", 1, 1, "trial"))
        go = lambda action, **d: self.assertEqual(admin.post(f"/superadmin/lajnaflex/shops/{shop['id']}/{action}", data={"_csrf_token": "t", **d}).status_code, 302)
        go("suspend")
        self.form(client, "payments", 402, flat=flat, amount=30)
        go("activate", months="1", paid="1", method="نقدي")
        self.form(client, "payments", flat=flat, amount=30)
        go("password")
        self.api(client, "state", code=401)
        go("delete")
        self.assertFalse((self.store.PHOTO_DIR / str(shop["id"])).exists())
        data, _ = self.panel()
        self.assertEqual((len(data["lj_shops"]), data["lj_total"]), (1, 10))

    def test_database_from_the_first_release_gets_its_trial(self):
        with self.store.db(write=True) as c:
            for column in ("status", "trial", "ends_at"):
                c.execute(f"ALTER TABLE buildings DROP COLUMN {column}")
            c.execute("ALTER TABLE flats DROP COLUMN since")
            c.execute("ALTER TABLE flats DROP COLUMN pre")
            c.execute("ALTER TABLE flats DROP COLUMN svc")
            c.execute("ALTER TABLE buildings DROP COLUMN photo")
            c.execute("UPDATE buildings SET created_at='2027-01-02 12:45:00'")
        self.store.init_db()
        self.store.init_db()
        with self.store.db() as c:
            row = c.execute("SELECT * FROM buildings").fetchone()
        self.assertEqual((row["status"], row["trial"], row["ends_at"]), ("active", 1, "2027-01-09 12:45:00"))


if __name__ == "__main__":
    unittest.main()
