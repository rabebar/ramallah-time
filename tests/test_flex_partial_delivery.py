import importlib
import os
import sys
import tempfile
import unittest


class PartialDeliveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["FLEX_DB_PATH"] = os.path.join(self.tmp.name, "flex.db")
        sys.modules.pop("flex_dryclean.app", None)
        self.m = importlib.import_module("flex_dryclean.app")
        self.c = self.m.app.test_client()
        self.signup(self.c, "599000001")
        self.c.post("/customers", data={"name": "زبون أول ثاني ثالث", "phone_prefix": "+970", "phone": "599111111", "address": "رام الله"})
        with self.m.db() as k:
            k.execute("INSERT INTO orders(business_id,order_no,customer_id,status,subtotal,total,paid,created_at) VALUES(1,'FLEX-000001',1,'جاهز',70,70,20,local_now())")
            k.execute("INSERT INTO order_items(order_id,service_name,quantity,unit,unit_price,line_total) VALUES(1,'قميص',5,'قطعة',8,40)")
            k.execute("INSERT INTO order_items(order_id,service_name,quantity,unit,unit_price,line_total) VALUES(1,'غسيل بالكيلو',3,'كيلو',10,30)")

    def tearDown(self):
        self.tmp.cleanup()

    def signup(self, client, phone):
        client.post("/register", data={"business_name": "مغسلة", "full_name": "مالك", "phone_prefix": "00970", "phone": phone,
                                       "password": "StrongPass123", "password_confirm": "StrongPass123", "currency": "ILS"})
        with self.m.db() as k:
            k.execute("UPDATE businesses SET subscription_status='active',subscription_end='2099-01-01T00:00'")

    def state(self):
        with self.m.db() as k:
            o = k.execute("SELECT * FROM orders WHERE id=1").fetchone()
            return o["status"], [r[0] for r in k.execute("SELECT delivered_qty FROM order_items WHERE order_id=1 ORDER BY id")], o["total"], o["paid"]

    def deliver(self, a, b, seen, client=None):
        return (client or self.c).post("/orders/1/deliver", data={"deliver_1": a, "deliver_2": b, "seen_delivered": seen})

    def test_full_cycle(self):
        self.deliver("2", "0", "0")
        self.assertEqual(self.state(), ("تسليم جزئي", [2, 0], 70, 20))
        self.deliver("2", "0", "0")  # double click
        self.assertEqual(self.state()[1], [2, 0])
        for bad in (("4", "0"), ("-1", "0"), ("1.5", "0"), ("x", "0"), ("0", "0"), ("nan", "0")):
            self.deliver(*bad, "2")
            self.assertEqual(self.state()[1], [2, 0], bad)
        page = self.c.get("/orders/1").get_data(as_text=True)
        self.assertIn("باقي 3", page)
        self.assertIn("واتساب: الباقي جاهز", page)
        today = self.c.get("/deliveries").get_data(as_text=True)
        self.assertIn("باقي: قميص × 3<", today)
        self.assertEqual(self.c.get("/api/deliveries").json["orders"], [])
        self.deliver("3", "1.5", "2")
        self.assertEqual(self.state()[:2], ("تسليم جزئي", [5, 1.5]))
        self.deliver("0", "1.5", "6.5") if False else self.c.post("/orders/1/deliver", data={"deliver_2": "1.5", "seen_delivered": "6.5"})
        self.assertEqual(self.state(), ("تم التسليم", [5, 3], 70, 20))
        self.c.post("/orders/1/deliver/undo", data={"batch": "3"})
        self.c.post("/orders/1/deliver/undo", data={"batch": "3"})  # double click
        self.assertEqual(self.state()[:2], ("تسليم جزئي", [5, 1.5]))
        self.assertEqual(self.c.get("/reports/export.xlsx").status_code, 200)

    def test_delivered_today_means_the_real_handover_day(self):
        def case(due, delivered, status="تم التسليم"):
            with self.m.db() as k:
                k.execute("UPDATE orders SET status=?,due_date=date(local_now(),?)||'T16:00',delivered_at=date(local_now(),?)||' 00:52:00'",
                          (status, due, delivered))
            return self.c.get("/deliveries").get_data(as_text=True)
        page = case("+0 day", "-1 day")  # due today, handed over yesterday
        self.assertNotIn("FLEX-000001", page)
        self.assertNotIn("تم تسليمه اليوم:", page)
        for due in ("-1 day", "+0 day", "+3 day"):  # handed over today, whatever the appointment was
            page = case(due, "+0 day")
            self.assertIn("تم تسليمه اليوم: 1", page)
            self.assertIn("<b>00:52</b>", page)
            self.assertNotIn("16:00", page)
            self.assertNotIn("متأخر", page)
        self.assertEqual(self.c.get("/api/deliveries").json["count"], 0)
        for due, shown in (("-1 day", True), ("+0 day", True), ("+1 day", False)):  # still waiting: by appointment, as before
            self.assertEqual("FLEX-000001" in case(due, None, "جاهز"), shown)

    def test_one_box_per_piece(self):
        page = self.c.get("/orders/1").get_data(as_text=True)
        self.assertEqual(page.count('name="deliver_1" value="1"'), 5)
        self.assertEqual(page.count('name="deliver_2" value="3"'), 1)
        self.c.post("/orders/1/deliver", data={"deliver_1": ["1", "1"], "seen_delivered": "0"})
        self.assertEqual(self.state()[:2], ("تسليم جزئي", [2, 0]))
        page = self.c.get("/orders/1").get_data(as_text=True)
        self.assertEqual(page.count('name="deliver_1" value="1"'), 3)
        self.assertEqual(page.count("checked disabled"), 2)
        self.c.post("/orders/1/deliver", data={"deliver_1": ["1"] * 4, "seen_delivered": "2"})
        self.c.post("/orders/1/deliver", data={"deliver_1": ["5", "-3"], "seen_delivered": "2"})
        self.assertEqual(self.state()[1], [2, 0])
        self.c.post("/orders/1/deliver", data={"deliver_1": ["1"] * 3, "deliver_2": "3", "seen_delivered": "2"})
        self.assertEqual(self.state()[:2], ("تم التسليم", [5, 3]))

    def test_status_buttons(self):
        self.deliver("2", "0", "0")
        self.c.post("/orders/1/status", data={"status": "تم التسليم"})
        self.assertEqual(self.state()[:2], ("تم التسليم", [5, 3]))
        self.c.post("/orders/1/status", data={"status": "جاهز"})
        self.assertEqual(self.state()[:2], ("جاهز", [2, 0]))
        self.c.post("/orders/1/status", data={"status": "تم التسليم"})
        self.c.post("/orders/1/status", data={"status": "إعادة تنظيف"})
        self.assertEqual(self.state()[:2], ("إعادة تنظيف", [0, 0]))

    def edit(self, rows):
        self.c.post("/orders/1/edit", data={"item_id[]": [r[0] for r in rows], "item_name[]": [r[1] for r in rows], "quantity[]": [r[2] for r in rows],
                                            "unit[]": [r[3] for r in rows], "unit_price[]": ["10"] * len(rows), "item_note[]": [""] * len(rows)})

    def test_edit_keeps_what_was_delivered(self):
        self.deliver("2", "0", "0")
        kilo = ("2", "غسيل بالكيلو", "3", "كيلو")
        self.edit([("1", "قميص", "1", "قطعة"), kilo])
        self.edit([kilo])
        self.edit([("", "قميص", "5", "قطعة"), kilo])
        self.assertEqual(self.state(), ("تسليم جزئي", [2, 0], 70, 20))
        self.edit([("1", "قميص", "4", "قطعة"), kilo, ("", "بدلة", "1", "قطعة")])
        self.assertEqual(self.state()[:3], ("تسليم جزئي", [2, 0, 0], 80))

    def test_no_status_chosen_gives_a_message(self):
        self.deliver("2", "0", "0")
        answer = self.c.post("/orders/1/status", data={}, follow_redirects=True)
        self.assertEqual(answer.status_code, 200)
        self.assertIn("اختر حالة جديدة", answer.get_data(as_text=True))
        self.assertEqual(self.state()[:2], ("تسليم جزئي", [2, 0]))
        self.assertEqual(self.c.post("/orders/1/status", data={"status": "x"}).status_code, 400)

    def test_other_laundry_cannot_touch_it(self):
        other = self.m.app.test_client()
        self.signup(other, "599000002")
        self.assertEqual(self.deliver("2", "0", "0", other).status_code, 404)
        self.assertEqual(other.post("/orders/1/deliver/undo", data={"batch": "1"}).status_code, 404)
        self.assertEqual(self.state()[1], [0, 0])

    def test_old_database_is_upgraded(self):
        with self.m.db() as k:
            k.execute("UPDATE orders SET status='تم التسليم'")
            k.execute("ALTER TABLE order_items DROP COLUMN delivered_qty")
            k.execute("DROP TABLE order_deliveries")
            k.execute("DELETE FROM settings WHERE key='migration:delivered_qty_backfill_v1'")
        self.m.init_db()
        self.m.init_db()
        self.assertEqual(self.state(), ("تم التسليم", [5, 3], 70, 20))
        self.assertEqual(self.c.get("/orders/1").status_code, 200)

    def test_delete_account_removes_history(self):
        self.deliver("2", "0", "0")
        with self.m.db() as k:
            self.m.delete_business_account(k, 1)
            self.assertEqual(k.execute("SELECT COUNT(*) FROM order_deliveries").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
