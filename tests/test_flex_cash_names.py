import re
import unittest

from tests import test_flex_partial_delivery


class CashNamesTest(unittest.TestCase):
    setUp = test_flex_partial_delivery.PartialDeliveryTest.setUp
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup

    def page(self, path="/cash-accounts", client=None):
        return (client or self.c).get(path).get_data(as_text=True)

    def test_names_match_the_totals(self):
        self.assertIn("لا توجد دفعات", self.page())
        self.c.post("/orders/1/payments", data={"amount": "10", "payment_method": "نقدي"})
        self.c.post("/orders/1/payments", data={"amount": "15.5", "payment_method": "بطاقة"})
        page = self.page()
        rows = re.findall(r'class="pay-row" data-pay="(\w+)".*?<b>(.*?)</b>.*?<strong>([\d.]+)', page, re.S)
        self.assertEqual(rows, [("card", "زبون أول ثاني ثالث", "15.50"), ("cash", "زبون أول ثاني ثالث", "10.00")])
        self.assertEqual(re.findall(r'data-total="([\d.]+)"', page), ["25.50", "10.00", "15.50"])

    def test_other_days_and_bad_dates(self):
        self.c.post("/orders/1/payments", data={"amount": "10", "payment_method": "نقدي"})
        with self.m.db() as k:
            k.execute("UPDATE payments SET paid_at='2026-08-10 09:05:00'")
        self.assertNotIn("pay-row\"", self.page())
        old = self.page("/cash-accounts?date=2026-08-10")
        self.assertIn("09:05", old)
        self.assertIn("date=2026-08-09", old)
        self.assertIn("date=2026-08-11", old)
        self.assertEqual(self.c.get("/cash-accounts?date=nonsense").status_code, 200)
        self.assertIn("/cash-accounts?date=2026-08-10", self.page("/orders/1?back=cash&day=2026-08-10"))

    def test_other_laundries_see_nothing(self):
        self.c.post("/orders/1/payments", data={"amount": "10", "payment_method": "نقدي"})
        other = self.m.app.test_client()
        self.signup(other, "599000002")
        self.assertNotIn("زبون أول", self.page(client=other))
