import unittest

from tests import test_flex_partial_delivery


class DeleteCustomerTest(unittest.TestCase):
    setUp = test_flex_partial_delivery.PartialDeliveryTest.setUp
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup

    def one(self, sql):
        with self.m.db() as k:
            return k.execute(sql).fetchone()[0]

    def add(self, phone, name="سعاد أحمد علي حسن"):
        return self.c.post("/customers", data={"name": name, "phone_prefix": "+970", "phone": phone, "address": "البيرة"}, follow_redirects=True).get_data(as_text=True)

    def test_first_and_family_name_are_enough(self):
        before = self.one("SELECT COUNT(*) FROM customers")
        self.add("599111221", "محمد")
        self.assertEqual(self.one("SELECT COUNT(*) FROM customers"), before)
        for name, phone in (("محمد حداد", "599111222"), ("محمد علي حداد", "599111223"), ("محمد علي حسن حداد", "599111224")):
            self.add(phone, name)
        self.assertEqual(self.one("SELECT COUNT(*) FROM customers"), before + 3)

    def test_without_orders_is_really_deleted(self):
        self.add("599222222")
        self.c.post("/customers/2/delete")
        self.assertEqual(self.one("SELECT COUNT(*) FROM customers"), 1)
        self.assertIn("تم إنشاء ملف الزبون", self.add("599222222"))

    def test_waiting_orders_block_it(self):
        page = self.c.post("/customers/1/delete", follow_redirects=True).get_data(as_text=True)
        self.assertIn("لم يُسلَّم بعد", page)
        self.assertIsNone(self.one("SELECT deleted_at FROM customers WHERE id=1"))

    def test_with_history_is_hidden_and_accounts_stay(self):
        self.c.post("/orders/1/status", data={"status": "تم التسليم"})
        self.assertIn("عليه مبلغ متبقٍ 50.00", self.c.get("/customers/1").get_data(as_text=True))
        self.c.post("/customers/1/delete")
        self.assertEqual((self.one("SELECT COUNT(*) FROM orders"), self.one("SELECT COUNT(*) FROM order_items")), (1, 2))
        self.assertNotIn("data-customer-card", self.c.get("/customers").get_data(as_text=True))
        self.assertEqual(self.c.get("/api/customers?q=زبون").json["customers"], [])
        self.assertEqual(self.c.get("/customers/1").status_code, 404)
        # a link to something deleted opens a clear page with a way back, not a blank one
        gone = self.c.get("/orders/999")
        self.assertEqual(gone.status_code, 404)
        self.assertIn("الطلب غير موجود", gone.get_data(as_text=True))
        self.assertIn('id="flex-main-nav"', gone.get_data(as_text=True))
        self.assertEqual(self.c.get("/no-such-page").status_code, 404)
        self.assertEqual(self.c.post("/customers/1/delete").status_code, 404)
        self.assertIn("زبون أول", self.c.get("/orders/1").get_data(as_text=True))
        self.assertEqual(self.c.get("/reports/export.xlsx").status_code, 200)
        self.c.post("/orders", data={"customer_id": "1", "customer_name": "x"})
        self.assertEqual(self.one("SELECT COUNT(*) FROM orders"), 1)
        self.m.init_db()
        self.assertIsNotNone(self.one("SELECT deleted_at FROM customers WHERE id=1"))
        self.assertIn("تمت استعادة ملفه", self.add("599111111"))
        self.assertIn("FLEX-000001", self.c.get("/customers/1").get_data(as_text=True))

    def test_other_laundry_cannot_delete(self):
        other = self.m.app.test_client()
        self.signup(other, "599000002")
        self.assertEqual(other.post("/customers/1/delete").status_code, 404)

    def test_old_database_gets_the_column(self):
        with self.m.db() as k:
            k.execute("ALTER TABLE customers DROP COLUMN deleted_at")
        self.m.init_db()
        self.assertEqual(self.c.get("/customers").status_code, 200)


if __name__ == "__main__":
    unittest.main()
