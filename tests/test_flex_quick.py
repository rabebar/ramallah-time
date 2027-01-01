import unittest
from datetime import timedelta
from pathlib import Path

from tests import test_flex_partial_delivery


class QuickOrderTest(unittest.TestCase):
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown
    setUp = test_flex_partial_delivery.PartialDeliveryTest.setUp

    def rows(self, sql, *values):
        with self.m.db() as k:
            return [dict(row) for row in k.execute(sql, values)]

    def service(self, name, treatment="غسيل وكوي"):
        return self.rows("SELECT * FROM services WHERE business_id=1 AND name=? AND treatment=?", name, treatment)[0]

    def send(self, customer, lines=None, client=None, **extra):
        shirt = self.service("قميص")
        body = {"token": "t1", "due": "2030-01-05", "customer": customer, "lines": lines or [{"id": shirt["id"], "quantity": 3, "note": "بقعة"}], **extra}
        return (client or self.c).post("/quick", json=body)

    def test_new_customer_and_order(self):
        rug, pants = self.service("سجاد", "حسب الوصف"), self.service("بنطال قماش", "كوي فقط")
        answer = self.send({"name": "ليث", "phone": "0599555123", "prefix": "970"}, paid=5, notes="مستعجل", method="بطاقة", lines=[
            {"id": rug["id"], "quantity": 6.5}, {"id": pants["id"], "quantity": 2, "note": "زر ناقص"}]).json
        order = self.rows("SELECT * FROM orders WHERE id=?", answer["id"])[0]
        self.assertEqual((order["due_date"], order["notes"], order["paid"], order["status"]), ("2030-01-05T18:00", "مستعجل", 5, "مستلم"))
        self.assertAlmostEqual(order["total"], 6.5 * rug["price"] + 2 * pants["price"])
        items = self.rows("SELECT service_name,quantity,item_note FROM order_items WHERE order_id=? ORDER BY id", answer["id"])
        self.assertEqual([(i["service_name"], i["quantity"], i["item_note"]) for i in items], [("سجاد", 6.5, ""), ("بنطال قماش — كوي فقط", 2, "زر ناقص")])
        self.assertEqual(self.rows("SELECT amount,payment_method FROM payments WHERE order_id=?", answer["id"]), [{"amount": 5, "payment_method": "بطاقة"}])
        self.assertEqual(answer["customer"]["phone"], "+970599555123")
        self.assertEqual(self.c.get(f"/orders/{answer['id']}").status_code, 200)
        self.assertIn("+970599555123", self.c.get("/quick").get_data(as_text=True))

    def test_same_tap_twice_is_one_order(self):
        first, second = (self.send({"name": "ليث", "phone": "0599555123"}).json for _ in range(2))
        self.assertEqual(first["id"], second["id"])
        self.assertNotEqual(self.send({"id": first["customer"]["id"]}, token="t2").json["id"], first["id"])

    def test_known_number_uses_the_same_file(self):
        first = self.send({"name": "ليث", "phone": "0599555123"}).json["customer"]["id"]
        for index, typed in enumerate(("599555123", "00970599555123", "+970599555123")):
            self.assertEqual(self.send({"name": "اسم آخر", "phone": typed}, token=f"x{index}").json["customer"], {"id": first, "name": "ليث", "phone": "+970599555123"})

    def test_without_a_number_then_added_later(self):
        first = self.send({"name": "محمد أحمد"}).json["customer"]
        second = self.send({"name": "محمد أحمد"}, token="t2").json["customer"]
        self.assertNotEqual(first["id"], second["id"])
        for path in (f"/customers/{first['id']}", "/customers", "/", "/deliveries", "/debts?all=1", "/reports/export.xlsx"):
            page = self.c.get(path)
            self.assertEqual(page.status_code, 200, path)
            self.assertNotIn(b":none:", page.data, path)
        self.c.post(f"/customers/{first['id']}/phone", data={"phone_prefix": "00972", "phone": "0561234567"})
        self.c.post(f"/customers/{second['id']}/phone", data={"phone_prefix": "00972", "phone": "0561234567"})
        self.assertEqual([r["display_phone"] for r in self.rows("SELECT display_phone FROM customers WHERE id IN (?,?) ORDER BY id", first["id"], second["id"])], ["+972561234567", ""])

    def test_opened_from_the_customer_page(self):
        first = self.send({"name": "ليث"}).json["customer"]["id"]
        page = self.c.get(f"/customers/{first}").get_data(as_text=True)
        self.assertIn(f"/quick?customer={first}", page)
        self.assertNotIn("new_order=1", page)
        self.assertEqual(self.c.get(f"/quick?customer={first}").status_code, 200)
        self.assertEqual(self.c.get("/quick?customer=999").status_code, 200)

    def test_invoice_by_whatsapp(self):
        from html import unescape
        from urllib.parse import unquote
        rug = self.service("سجاد", "حسب الوصف")
        saved = self.send({"name": "ليث سالم", "phone": "0599555123", "prefix": "970"}, paid=5, lines=[
            {"id": self.service("قميص")["id"], "quantity": 3, "note": "بقعة"}, {"id": rug["id"], "quantity": 6.5}]).json
        link, text = saved["invoice"], unquote(saved["invoice"])
        self.assertTrue(link.startswith("https://wa.me/970599555123?text="))
        for part in ("مرحبا ليث", saved["order_no"], "قميص، غسيل وكوي: العدد 3", "(ملاحظة: بقعة)", "سجاد: 6.5 متر مربع", "الإجمالي", "المدفوع: 5.00", "موعد التسليم: 05/01/2030"):
            self.assertIn(part, text)
        self.assertIn(link, unescape(self.c.get(f"/orders/{saved['id']}").get_data(as_text=True)))
        self.assertEqual(self.send({"id": saved["customer"]["id"]}).json["invoice"], link)
        none = self.send({"name": "بلا رقم"}, token="t2").json
        self.assertEqual(none["invoice"], "")
        self.assertNotIn("إرسال نص عبر واتساب", self.c.get(f"/orders/{none['id']}").get_data(as_text=True))

    def test_invoice_pdf(self):
        with self.m.db() as k:
            k.execute("UPDATE businesses SET address='رام الله',invoice_note='شكرًا\nلثقتكم'")
        saved = self.send({"name": "بلا رقم" + "طويل" * 40}, paid=5, lines=[{"id": self.service("قميص")["id"], "quantity": 2, "note": "بقعة كبيرة " * 15}] * 25).json
        page = self.c.get(f"/orders/{saved['id']}").get_data(as_text=True)
        self.assertIn(saved["pdf"], page)  # offered to customers without a number too
        self.assertIn(f'data-share-pdf="{saved["order_no"]}.pdf"', page)
        for currency in self.m.CURRENCIES:
            with self.m.db() as k:
                k.execute("UPDATE businesses SET currency=?", (currency,))
            file = self.c.get(saved["pdf"])
            self.assertEqual((file.status_code, file.mimetype, file.headers["Cache-Control"]), (200, "application/pdf", "no-store"))
            self.assertTrue(file.data.startswith(b"%PDF"))
            self.assertIn(b"/Count 1\n", file.data)
        self.assertEqual(self.c.get("/orders/999/invoice.pdf").status_code, 404)
        self.assertEqual(self.m.app.test_client().get(saved["pdf"]).status_code, 302)  # signed-in only

    def test_phone_camera_scan(self):
        saved = self.send({"name": "ليث"}).json
        answer = self.c.post("/api/scan", json={"code": saved["order_no"]}).json
        self.assertEqual(answer["url"], f"/orders/{saved['id']}")
        self.assertIn("camera=(self)", self.c.get("/").headers["Permissions-Policy"])
        for name in ("zxing-reader.js", "zxing_reader.wasm"):
            with self.c.get(f"/static/vendor/{name}") as file:
                self.assertEqual(file.status_code, 200)
        other = self.m.app.test_client()
        self.signup(other, "599000078")
        self.assertEqual(other.post("/api/scan", json={"code": saved["order_no"]}).status_code, 404)

    def test_refused(self):
        before = self.rows("SELECT COUNT(*) n FROM orders")
        shirt = self.service("قميص")["id"]
        for customer, extra in (({"name": ""}, {}), ({"name": "ليث", "phone": "0599"}, {}), ({"id": 999}, {}), ({"name": "ليث"}, {"due": "x"}),
                                ({"name": "ليث"}, {"paid": "nan"}), ({"name": "ليث"}, {"lines": [{"id": shirt, "quantity": 0}]}),
                                ({"name": "ليث"}, {"lines": [{"id": 99999, "quantity": 1}]})):
            answer = self.send(customer, **extra)
            self.assertEqual(answer.status_code, 400, (customer, extra))
            self.assertTrue(answer.json["error"])
        self.assertEqual(self.rows("SELECT COUNT(*) n FROM orders"), before)
        self.assertFalse(self.rows("SELECT 1 FROM customers WHERE name='ليث'"))

    def test_other_laundry(self):
        other = self.m.app.test_client()
        self.signup(other, "599000077")
        mine = self.rows("SELECT id FROM customers WHERE business_id=1")[0]["id"]
        self.assertEqual(self.send({"id": mine}, client=other).status_code, 400)
        self.assertEqual(self.send({"name": "ليث"}, client=other).status_code, 400)  # the first laundry's service
        self.assertEqual(self.m.app.test_client().get("/quick").status_code, 302)

    def test_every_picture_exists_and_the_most_used_come_first(self):
        folder = Path(self.m.__file__).parent / "static" / "pieces"
        for picture, _ in (*self.m.PIECE_PICTURES, ("cover", ""), ("tote", "")):
            self.assertTrue((folder / f"{picture}.webp").exists(), picture)
        towel = self.service("منشفة", "حسب الوصف")["id"]
        with self.m.app.test_request_context(), self.m.db() as k:
            self.assertFalse([p["name"] for p in self.m.quick_pieces(k, 1) if p["img"] == "cover"])
        self.send({"name": "ليث"}, lines=[{"id": towel, "quantity": 1}])
        with self.m.app.test_request_context(), self.m.db() as k:
            self.assertEqual(self.m.quick_pieces(k, 1)[0]["name"], "قميص")  # one order does not move the pictures
        self.send({"name": "ليث"}, token="t3", lines=[{"id": towel, "quantity": 1}] * 30)
        with self.m.app.test_request_context(), self.m.db() as k:
            self.assertEqual(self.m.quick_pieces(k, 1)[0]["name"], "منشفة")


if __name__ == "__main__":
    unittest.main()
