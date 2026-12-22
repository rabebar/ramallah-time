import re
import unittest

from tests import test_flex_partial_delivery


class StaffTest(unittest.TestCase):
    setUp = test_flex_partial_delivery.PartialDeliveryTest.setUp
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup

    def one(self, sql):
        with self.m.db() as k:
            return k.execute(sql).fetchone()[0]

    def add(self, phone="599333333", client=None):
        return (client or self.c).post("/settings/staff", data={"full_name": "أحمد", "phone_prefix": "00970", "phone": phone},
                                       follow_redirects=True).get_data(as_text=True)

    def worker(self):
        password = re.search(r"كلمة المرور: <bdi[^>]*>([^<]+)", self.add()).group(1)
        client = self.m.app.test_client()
        self.enter(client, password)
        return client, password

    def enter(self, client, password):
        return client.post("/login", data={"phone_prefix": "00970", "phone": "0599333333", "password": password})

    def test_password_is_shown_once_and_one_worker_only(self):
        self.assertIn("كلمة المرور: <bdi", self.add())
        self.assertNotIn("كلمة المرور: <bdi", self.c.get("/settings/business").get_data(as_text=True))
        self.assertIn("احذفه أولاً", self.add("599444444"))
        self.assertEqual(self.one("SELECT COUNT(*) FROM users"), 2)

    def test_worker_pages(self):
        w, _ = self.worker()
        for path in ("/", "/customers", "/customers/1", "/orders/1", "/deliveries", "/debts", "/api/customers?q=زبون", "/api/deliveries"):
            self.assertEqual(w.get(path).status_code, 200, path)
        # every other route, today's and tomorrow's, is closed
        open_to_all = self.m.STAFF_ENDPOINTS | {"logout", "static", "service_worker", "health"}
        closed = [r for r in self.m.app.url_map.iter_rules() if r.endpoint not in open_to_all]
        self.assertGreater(len(closed), 15)
        with self.m.db() as k:
            before = "\n".join(k.iterdump())
        for rule in closed:
            path = re.sub(r"<any[^>]*>", "delete", re.sub(r"<int:[^>]*>", "1", rule.rule))
            method = "POST" if "POST" in rule.methods else "GET"
            r = w.open(path, method=method, data={"amount": "5", "category": "x", "name": "x", "price": "1"} if method == "POST" else None)
            self.assertEqual((r.status_code, r.headers.get("Location")), (302, "/"), path)
        with self.m.db() as k:
            self.assertEqual("\n".join(k.iterdump()), before)
        home = w.get("/").get_data(as_text=True)
        self.assertNotIn("/cash-accounts", home)
        self.assertNotIn("/settings", home)
        self.assertNotIn("تعديل الفاتورة", w.get("/orders/1").get_data(as_text=True))
        self.assertNotIn("حذف الزبون", w.get("/customers/1").get_data(as_text=True))

    def test_work_is_signed_and_catalog_is_safe(self):
        w, _ = self.worker()
        services = self.one("SELECT COUNT(*) FROM services")
        w.post("/orders", data={"customer_id": "1", "customer_name": "x", "customer_phone": "599111111", "item_type[]": "manual", "service_id[]": "",
                                "manual_name[]": "شي", "item_unit[]": "قطعة", "item_treatment[]": "حسب الوصف",
                                "item_price[]": "10", "quantity[]": "1", "item_note[]": "", "save_manual[]": "1", "paid": "4"})
        self.assertEqual(self.one("SELECT COUNT(*) FROM orders"), 2)
        self.assertEqual(self.one("SELECT COUNT(*) FROM services"), services)
        w.post("/orders/1/payments", data={"amount": "5"})
        self.c.post("/orders/1/payments", data={"amount": "5"})
        with self.m.db() as k:
            self.assertEqual([r[0] for r in k.execute("SELECT created_by FROM payments WHERE order_id=1 ORDER BY id")], ["أحمد", None])
        self.assertEqual(self.one("SELECT created_by FROM orders WHERE id=2"), "أحمد")
        self.assertIn("مين سجّل؟", self.c.get("/orders/1").get_data(as_text=True))
        self.assertNotIn("مين سجّل؟", w.get("/orders/1").get_data(as_text=True))

    def test_new_password_and_delete_sign_the_worker_out(self):
        w, old = self.worker()
        page = self.c.post("/settings/staff/2/password", follow_redirects=True).get_data(as_text=True)
        self.assertTrue(w.get("/").headers["Location"].endswith("/login"))
        self.enter(w, old)
        self.assertEqual(w.get("/").status_code, 302)
        self.enter(w, re.search(r"كلمة المرور: <bdi[^>]*>([^<]+)", page).group(1))
        self.assertEqual(w.get("/").status_code, 200)
        self.c.post("/settings/staff/2/delete")
        self.assertEqual(w.get("/").status_code, 302)
        self.assertEqual(self.one("SELECT COUNT(*) FROM users"), 1)

    def test_owner_and_other_laundries_are_untouchable(self):
        self.add()
        self.assertEqual(self.c.post("/settings/staff/1/delete").status_code, 404)
        other = self.m.app.test_client()
        self.signup(other, "599000002")
        self.assertEqual(other.post("/settings/staff/2/delete").status_code, 404)
        self.assertEqual(other.post("/settings/staff/2/password").status_code, 404)
        self.assertIn("استعمل رقم ثاني", self.add("599333333", other))
        self.assertIn("استعمل رقم ثاني", self.add("599000001", other))

    def test_old_database_gets_the_columns(self):
        with self.m.db() as k:
            k.execute("ALTER TABLE orders DROP COLUMN created_by")
            k.execute("ALTER TABLE payments DROP COLUMN created_by")
        self.m.init_db()
        self.assertEqual(self.c.get("/orders/1").status_code, 200)


if __name__ == "__main__":
    unittest.main()
