import importlib
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo


class FlexLaunchFixesTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["FLEX_DB_PATH"] = os.path.join(self.temp_dir.name, "flex.db")
        self.old_tz = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"  # Render's servers run on UTC
        time.tzset()
        sys.modules.pop("flex_dryclean.app", None)
        self.m = importlib.import_module("flex_dryclean.app")
        self.m.app.config["TESTING"] = True
        self.c = self.m.app.test_client()

    def tearDown(self):
        if self.old_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = self.old_tz
        time.tzset()
        self.temp_dir.cleanup()

    def register(self, client, phone="599000001", currency="ILS", prefix="00970"):
        client.post("/register", data={"business_name": "مغسلة", "full_name": "مالك", "phone_prefix": prefix, "phone": phone,
                                       "password": "StrongPass123", "password_confirm": "StrongPass123", "currency": currency})
        with self.m.db() as k:
            k.execute("UPDATE businesses SET subscription_status='active',subscription_end='2099-01-01T00:00'")

    def order(self, client):
        client.post("/customers", data={"name": "زبون أول ثاني ثالث", "phone_prefix": "+970", "phone": "599111111", "address": "رام الله"})
        with self.m.db() as k:
            service = k.execute("SELECT id FROM services WHERE business_id=1 AND active=1 LIMIT 1").fetchone()[0]
            customer = k.execute("SELECT id,display_phone FROM customers").fetchone()
        return client.post("/orders", data={"customer_id": customer[0], "customer_phone": customer[1], "customer_name": "زبون",
                                            "item_type[]": "catalog", "service_id[]": service, "quantity[]": "2",
                                            "item_price[]": "0", "paid": "5"})

    def test_times_follow_the_laundry_time_zone(self):
        self.register(self.c, phone="55123456", currency="KWD", prefix="00965")
        self.order(self.c)
        kuwait_now = datetime.now(ZoneInfo("Asia/Kuwait"))
        with self.m.db() as k:
            self.assertEqual(k.execute("SELECT timezone FROM businesses").fetchone()[0], "Asia/Kuwait")
            created = datetime.fromisoformat(k.execute("SELECT created_at FROM orders").fetchone()[0])
            paid_at = datetime.fromisoformat(k.execute("SELECT paid_at FROM payments").fetchone()[0])
        self.assertLess(abs((created - kuwait_now.replace(tzinfo=None)).total_seconds()), 120)
        self.assertLess(abs((paid_at - kuwait_now.replace(tzinfo=None)).total_seconds()), 120)
        due = (kuwait_now.replace(tzinfo=None, second=0, microsecond=0)).isoformat(timespec="minutes")
        with self.m.db() as k:
            k.execute("UPDATE orders SET due_date=datetime(?, '+45 minutes')", (due,))
            k.execute("UPDATE orders SET due_date=strftime('%Y-%m-%dT%H:%M', due_date)")
        page = self.c.get("/").get_data(as_text=True)
        self.assertRegex(page, r"متبقي (4[3-5]) د")
        # Changing the currency moves the clock too
        self.c.post("/settings/business", data={"business_name": "مغسلة", "currency": "JOD"})
        with self.m.db() as k:
            self.assertEqual(k.execute("SELECT timezone FROM businesses").fetchone()[0], "Asia/Amman")

    def test_bad_numbers_give_a_message_not_a_crash(self):
        self.register(self.c)
        self.order(self.c)
        cases = [("/orders/1/payments", {"amount": "abc"}), ("/expenses", {"amount": "x"}),
                 ("/cash/close", {"actual_cash": "x", "opening_cash": "0"}),
                 ("/settings/services", {"category": "a", "name": "b", "unit": "قطعة", "price": "x"}),
                 ("/settings/services/1", {"category": "a", "name": "b", "unit": "قطعة", "price": "x"}),
                 ("/orders/1/edit", {"item_name[]": "a", "quantity[]": "1", "unit_price[]": "1", "discount": "x"}),
                 ("/orders/1/edit", {"item_name[]": "a", "quantity[]": "z", "unit_price[]": "1"})]
        for path, data in cases:
            self.assertEqual(self.c.post(path, data=data).status_code, 302, path)
        with self.m.db() as k:
            customer = k.execute("SELECT id,display_phone FROM customers").fetchone()
            service = k.execute("SELECT id FROM services WHERE business_id=1 AND active=1 LIMIT 1").fetchone()[0]
            before = k.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        bad = self.c.post("/orders", data={"customer_id": customer[0], "customer_phone": customer[1], "customer_name": "x",
                                           "item_type[]": "catalog", "service_id[]": service, "quantity[]": "abc"})
        self.assertEqual(bad.status_code, 302)
        with self.m.db() as k:
            self.assertEqual(k.execute("SELECT COUNT(*) FROM orders").fetchone()[0], before)
            self.assertEqual(k.execute("SELECT paid FROM orders WHERE id=1").fetchone()[0], 5)

    def test_password_change_reset_and_login_lock(self):
        self.register(self.c)
        wrong = self.c.post("/settings/password", data={"current_password": "nope", "new_password": "NewStrongPass9", "new_password_confirm": "NewStrongPass9"})
        self.assertEqual(wrong.status_code, 302)
        self.c.post("/settings/password", data={"current_password": "StrongPass123", "new_password": "NewStrongPass9", "new_password_confirm": "NewStrongPass9"})
        self.assertIn(b"change_password" if False else "تغيير كلمة المرور".encode(), self.c.get("/settings/business").data)
        other = self.m.app.test_client()
        self.assertTrue(other.post("/login", data={"phone": "599000001", "password": "NewStrongPass9"}).headers["Location"].endswith("/"))
        other.post("/logout")
        for i in range(self.m.LOGIN_LOCK_ATTEMPTS):
            other.post("/login", data={"phone": "599000001", "password": f"wrong{i}"})
        locked = other.post("/login", data={"phone": "599000001", "password": "NewStrongPass9"}, follow_redirects=True)
        self.assertIn("محاولات دخول خاطئة كثيرة".encode(), locked.data)
        with self.m.db() as k:
            temporary = self.m.reset_owner_password(k, 1)
        self.assertGreaterEqual(len(temporary), 12)
        self.assertIsNone(self.m.password_problem(temporary, temporary))
        ok = other.post("/login", data={"phone": "599000001", "password": temporary})
        self.assertFalse(ok.headers["Location"].endswith("/login"))

    def test_restart_keeps_the_laundry_price_list(self):
        self.register(self.c)
        with self.m.db() as k:
            k.execute("UPDATE services SET name='بنطال' WHERE business_id=1 AND name='بنطال قماش'")
            k.execute("UPDATE services SET active=1 WHERE business_id=1 AND category='خدمات' AND name='كوي فقط'")
            renamed = k.execute("SELECT COUNT(*) FROM services WHERE business_id=1 AND name='بنطال'").fetchone()[0]
            total = k.execute("SELECT COUNT(*) FROM services WHERE business_id=1").fetchone()[0]
        self.m.init_db()  # what every deploy runs
        with self.m.db() as k:
            self.assertEqual(k.execute("SELECT COUNT(*) FROM services WHERE business_id=1 AND name='بنطال'").fetchone()[0], renamed)
            self.assertEqual(k.execute("SELECT COUNT(*) FROM services WHERE business_id=1").fetchone()[0], total)
            self.assertEqual(k.execute("SELECT active FROM services WHERE business_id=1 AND category='خدمات' AND name='كوي فقط'").fetchone()[0], 1)


    def test_printer_setting_and_real_barcode(self):
        self.register(self.c)
        self.order(self.c)
        page = self.c.get("/orders/1").get_data(as_text=True)
        self.assertIn('class="order-barcode"', page)
        self.assertIn('aria-label="FLEX-000001"', page)
        self.assertNotIn("|||| || | ||||", page)
        self.assertIn('class="print-a4"', page)
        self.assertNotIn("@page { size: auto", page)
        self.c.post("/settings/business", data={"business_name": "مغسلة", "currency": "ILS", "printer_type": "80"})
        page = self.c.get("/orders/1").get_data(as_text=True)
        self.assertIn('class="print-80"', page)
        self.assertIn("@page { size: auto", page)
        self.assertIn("width: 72mm", page)
        self.c.post("/settings/business", data={"business_name": "مغسلة", "currency": "ILS", "printer_type": "laser9000"})
        with self.m.db() as k:
            self.assertEqual(k.execute("SELECT printer_type FROM businesses").fetchone()[0], "a4")
        svg = str(self.m.barcode_svg("FLEX-000123"))
        self.assertIn("viewBox=", svg)
        self.assertGreater(svg.count("<rect"), 20)

    def test_todays_deliveries_page_api_and_whatsapp(self):
        self.register(self.c)
        self.order(self.c)
        with self.m.db() as k:
            now = k.execute("SELECT local_now()").fetchone()[0]
            k.execute("UPDATE orders SET due_date=strftime('%Y-%m-%dT%H:%M', datetime(?, '+20 minutes')), status='جاهز' WHERE id=1", (now,))
        page = self.c.get("/deliveries").get_data(as_text=True)
        self.assertIn("تسليمات اليوم", page)
        self.assertIn("FLEX-000001", page)
        self.assertIn("https://wa.me/970599111111?text=", page)
        self.assertIn('class="nav-badge">1<', page)
        # the bell keeps every alert, separately for each account on the device
        self.assertIn('id="flex-bell"', page)
        self.assertIn('data-alerts="flex-alerts-1-1"', page)
        self.assertNotIn('id="flex-bell"', self.m.app.test_client().get("/login").get_data(as_text=True))
        api = self.c.get("/api/deliveries").json
        self.assertEqual(api["count"], 1)
        self.assertTrue(0 <= api["orders"][0]["minutes_left"] <= 20)
        done = self.c.post("/orders/1/status", data={"status": "تم التسليم", "return": "today"})
        self.assertTrue(done.headers["Location"].endswith("/deliveries"))
        self.assertEqual(self.c.get("/api/deliveries").json["count"], 0)
        self.assertIn("تم تسليمه اليوم:", self.c.get("/deliveries").get_data(as_text=True))
        # yesterday's undelivered order still shows as late
        with self.m.db() as k:
            k.execute("UPDATE orders SET status='جاهز', due_date=strftime('%Y-%m-%dT%H:%M', datetime(?, '-1 day')) WHERE id=1", (now,))
        self.assertIn("متأخر من", self.c.get("/deliveries").get_data(as_text=True))
        self.assertEqual(self.c.get("/api/deliveries").json["count"], 1)

    def png(self, size=(900, 300), color=(200, 30, 30)):
        import io
        from PIL import Image
        buffer = io.BytesIO()
        Image.new("RGB", size, color).save(buffer, "PNG")
        buffer.seek(0)
        return buffer

    def test_owner_logo_on_screen_and_invoice(self):
        import io
        self.register(self.c)
        self.order(self.c)
        self.assertEqual(self.c.get("/business-logo").status_code, 404)
        page = self.c.get("/orders/1").get_data(as_text=True)
        self.assertIn("flex-logo-light.png", page)
        # not a picture: refused
        bad = self.c.post("/settings/logo", data={"logo": (io.BytesIO(b"<svg onload=alert(1)>"), "x.svg")},
                          content_type="multipart/form-data", follow_redirects=True).get_data(as_text=True)
        self.assertIn("الملف ليس صورة", bad)
        self.assertEqual(self.c.get("/business-logo").status_code, 404)
        # a real picture: stored small, shown in the top bar and on the invoice
        self.c.post("/settings/logo", data={"logo": (self.png(), "logo.png")}, content_type="multipart/form-data")
        logo = self.c.get("/business-logo")
        self.assertEqual(logo.status_code, 200)
        self.assertEqual(logo.mimetype, "image/png")
        from PIL import Image
        self.assertLessEqual(max(Image.open(io.BytesIO(logo.data)).size), 600)
        page = self.c.get("/orders/1").get_data(as_text=True)
        self.assertIn('class="is-custom" src="/business-logo?v=', page)
        self.assertIn('class="brand-logo is-custom"', page)
        # another laundry never sees this logo
        other = self.m.app.test_client()
        self.register(other, phone="599000002")
        self.assertEqual(other.get("/business-logo").status_code, 404)
        # delete brings FLEX back
        self.c.post("/settings/logo/delete")
        self.assertEqual(self.c.get("/business-logo").status_code, 404)
        self.assertIn("flex-logo-light.png", self.c.get("/orders/1").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
