import unittest

from tests import test_flex_partial_delivery


class ReadyTest(unittest.TestCase):
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown

    def setUp(self):
        test_flex_partial_delivery.PartialDeliveryTest.setUp(self)
        with self.m.db() as k:
            k.execute("UPDATE orders SET status='مستلم'")

    def page(self, path):
        return self.c.get(path).get_data(as_text=True)

    def row(self):
        with self.m.db() as k:
            return dict(k.execute("SELECT status,ready_at,location FROM orders WHERE id=1").fetchone())

    def ready(self, location="", client=None, **extra):
        return (client or self.c).post("/orders/1/ready", data={"location": location, **extra})

    def listed(self, state):
        return "FLEX-000001" in self.page(f"/?state={state}")

    def test_ready_and_stand(self):
        self.assertNotIn("واتساب: طلبك جاهز", self.page("/orders/1"))
        self.assertEqual((self.listed("ready"), self.listed("work")), (False, True))
        self.ready(" a3 ")
        self.assertEqual((self.row()["status"], self.row()["location"]), ("جاهز", "A3"))
        page = self.page("/orders/1")
        self.assertIn("واتساب: طلبك جاهز", page)
        self.assertIn("<strong>A3</strong>", page)
        self.assertEqual((self.listed("ready"), self.listed("work")), (True, False))
        self.assertIn("FLEX-000001", self.page("/?q=A3"))
        order = self.c.get("/api/customers?q=زبون").json["customers"][0]["orders"][0]
        self.assertEqual((order["ready"], order["location"]), (True, "A3"))
        first = self.row()["ready_at"]
        self.ready("12")
        self.assertEqual((self.row()["ready_at"], self.row()["location"]), (first, "12"))
        self.c.post("/orders/1/status", data={"status": "إعادة تنظيف"})
        self.assertEqual((self.row()["ready_at"], self.row()["location"]), (None, None))

    def test_message_from_the_ready_list_and_when_it_was_sent(self):
        def sent():
            return self.c.post("/orders/1/message-sent")
        self.assertEqual(sent().status_code, 404)  # not ready yet
        self.ready("A1")
        page = self.page("/?state=ready")
        self.assertIn("واتساب: طلبك جاهز", page)
        self.assertNotIn("تم الإرسال ✓", page)
        self.assertNotIn("data-ready-msg", self.page("/"))
        self.assertTrue(sent().json["ok"])
        for path in ("/?state=ready", "/orders/1"):
            self.assertIn("تم الإرسال ✓", self.page(path))
        self.ready("B2")  # only another stand
        self.c.post("/orders/1/status", data={"status": "جاهز"})
        self.assertIn("تم الإرسال ✓", self.page("/?state=ready"))
        self.c.post("/orders/1/status", data={"status": "إعادة تنظيف"})
        with self.m.db() as k:
            k.execute("UPDATE orders SET ready_msg_at='2020-01-01 10:00:00'")
        self.ready()  # ready again after more work: a new message is due
        self.assertNotIn("تم الإرسال ✓", self.page("/?state=ready"))
        with self.m.db() as k:
            k.execute("UPDATE customers SET phone='',display_phone=NULL")
        self.assertIn("لا يوجد رقم هاتف", self.page("/?state=ready"))

    def test_partial_before_and_after_ready(self):
        self.c.post("/orders/1/deliver", data={"deliver_1": "2", "deliver_2": "0", "seen_delivered": "0"})
        self.assertNotIn("واتساب: الباقي جاهز", self.page("/orders/1"))  # the rest is still in work
        self.assertTrue(self.listed("work"))
        self.ready("B")
        self.assertEqual(self.row()["status"], "تسليم جزئي")
        self.assertIn("واتساب: الباقي جاهز", self.page("/orders/1"))
        self.assertTrue(self.listed("ready"))
        self.assertIn("data-customer-card", self.page("/debts"))

    def test_partial_of_a_ready_order_keeps_the_rest_ready(self):
        self.ready("C")
        self.c.post("/orders/1/deliver", data={"deliver_1": "2", "deliver_2": "0", "seen_delivered": "0"})
        self.assertEqual((self.row()["status"], self.row()["location"]), ("تسليم جزئي", "C"))
        self.assertIn("واتساب: الباقي جاهز", self.page("/orders/1"))

    def test_debt_stays_when_the_rest_is_marked_ready(self):
        self.c.post("/orders/1/deliver", data={"deliver_1": "2", "deliver_2": "0", "seen_delivered": "0"})
        self.c.post("/orders/1/status", data={"status": "جاهز"})
        self.assertIn("data-customer-card", self.page("/debts"))

    def test_delivered_is_closed_and_stand_is_free(self):
        self.ready("D")
        self.c.post("/orders/1/status", data={"status": "تم التسليم"})
        self.ready("E")
        self.assertEqual((self.row()["status"], self.row()["location"]), ("تم التسليم", "D"))
        self.assertNotIn("FLEX-000001", self.page("/?q=D3"))
        self.assertNotIn("المكان: <b>D", self.page("/"))

    def test_from_todays_deliveries(self):
        with self.m.db() as k:
            k.execute("UPDATE orders SET due_date=strftime('%Y-%m-%dT12:00',local_now())")
        self.assertIn("quick-ready", self.page("/deliveries"))
        self.assertTrue(self.ready("7", **{"return": "today"}).headers["Location"].endswith("/deliveries"))
        page = self.page("/deliveries")
        self.assertNotIn("quick-ready", page)
        self.assertIn("المكان: <b>7</b>", page)

    def test_iphone_icon(self):
        page = self.m.app.test_client().get("/login").get_data(as_text=True)
        self.assertIn('rel="apple-touch-icon"', page)
        icon = self.c.get("/static/apple-touch-icon.png")
        self.assertEqual((icon.status_code, icon.mimetype), (200, "image/png"))

    def test_private_and_old_database(self):
        other = self.m.app.test_client()
        self.signup(other, "599000002")
        self.assertEqual(self.ready("X", other).status_code, 404)
        with self.m.db() as k:
            k.execute("ALTER TABLE orders DROP COLUMN ready_at")
            k.execute("ALTER TABLE orders DROP COLUMN location")
        self.m.init_db()
        self.assertEqual(self.c.get("/?state=ready").status_code, 200)


if __name__ == "__main__":
    unittest.main()
