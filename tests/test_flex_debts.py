import unittest
from urllib.parse import unquote

from tests import test_flex_partial_delivery


class DebtsTest(unittest.TestCase):
    setUp = test_flex_partial_delivery.PartialDeliveryTest.setUp
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup

    def page(self, path="/debts", client=None):
        return (client or self.c).get(path).get_data(as_text=True)

    def test_taken_or_all(self):
        self.assertNotIn("data-customer-card", self.page())  # still in the shop
        self.assertIn("زبون أول", self.page("/debts?all=1"))
        self.c.post("/orders/1/status", data={"status": "تم التسليم"})
        page = self.page()
        self.assertIn("<strong>50.00", page)
        self.assertIn("حسابك عندنا لسا مفتوح", unquote(page))

    def test_orders_of_one_customer_are_summed_and_payment_clears(self):
        with self.m.db() as k:
            k.execute("INSERT INTO orders(business_id,order_no,customer_id,status,subtotal,total,paid,created_at) VALUES(1,'FLEX-000002',1,'تم التسليم',30,30,0,local_now())")
            k.execute("INSERT INTO orders(business_id,order_no,customer_id,status,subtotal,total,paid,created_at) VALUES(1,'FLEX-000003',1,'تم التسليم',30,30,30,local_now())")
        self.c.post("/orders/1/status", data={"status": "تم التسليم"})
        page = self.page()
        self.assertEqual(page.count("data-customer-card"), 1)
        self.assertIn("<strong>80.00", page)
        self.assertNotIn("FLEX-000003", page)
        self.assertIn('name="back" value="debts"', self.page("/orders/1?back=debts"))
        self.assertNotIn('name="back"', self.page("/orders/1"))
        self.assertTrue(self.c.post("/orders/1/payments", data={"amount": "50", "back": "debts"}).headers["Location"].endswith("/debts"))
        self.assertTrue(self.c.post("/orders/2/payments", data={"amount": "10"}).headers["Location"].endswith("/orders/2"))
        self.assertIn("<strong>20.00", self.page())

    def test_deleted_customer_still_owes(self):
        self.c.post("/orders/1/status", data={"status": "تم التسليم"})
        self.c.post("/customers/1/delete")
        page = self.page()
        self.assertIn("زبون أول", page)
        self.assertNotIn('/customers/1"', page)

    def test_private_to_each_laundry(self):
        other = self.m.app.test_client()
        self.assertEqual(other.get("/debts").status_code, 302)
        self.signup(other, "599000002")
        self.assertNotIn("زبون أول", self.page("/debts?all=1", other))


if __name__ == "__main__":
    unittest.main()
