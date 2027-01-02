import importlib
import io
import os
import re
import sys
import tempfile
import unittest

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
        for name in [n for n in sys.modules if n.startswith("lajnaflex")]:
            sys.modules.pop(name)
        cls.m, cls.store = importlib.import_module("lajnaflex.app"), importlib.import_module("lajnaflex.store")

    @classmethod
    def tearDownClass(cls):
        os.environ.pop("LAJNAFLEX_DB_PATH")
        cls.temp.cleanup()

    def setUp(self):
        with self.store.db(write=True) as c:
            for table in ("reminders", "payments", "flats", "buildings", "login_failures"):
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
        self.assertEqual((s["fees"][-1]["amt"], s["flats"][0]["tel"], s["flats"][0]["old"]), (6000, "970599123456", 10000))
        log = " ".join(r["text"] for r in self.api(self.c, "log")["log"])
        for text in ("مصروف نظافة", "من 50 ₪ إلى 60 ₪", "الدين السابق"):
            self.assertIn(text, log)

    def test_reminders_and_csrf(self):
        self.assertIn(str(self.flat), self.api(self.c, f"reminders/{self.flat}/sent", {})["state"]["sent"])
        self.assertEqual(self.c.post("/api/posts", json={"kind": "notice", "text": "x"}).status_code, 403)
        self.assertEqual(self.c.post("/api/posts", json={}, headers={**HEAD, "Origin": "https://evil.example"}).status_code, 403)

    def test_password_change(self):
        viewer = self.viewer()
        self.api(viewer, "password", {"current": "wrong", "new": "jabal77kk", "again": "jabal77kk"}, 400)
        self.api(self.c, "password", {"current": "zait2026x", "new": "jabal77kk", "again": "jabal77kk"})
        self.api(self.c, "state")


if __name__ == "__main__":
    unittest.main()
