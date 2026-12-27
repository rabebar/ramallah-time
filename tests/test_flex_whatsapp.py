import re
import unittest
from urllib.parse import unquote

from tests import test_flex_partial_delivery


class WhatsAppTest(unittest.TestCase):
    """Messages to customers never carry prices, amounts or order numbers."""
    setUp = test_flex_partial_delivery.PartialDeliveryTest.setUp
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup

    def message(self, path):
        texts = [unquote(t) for t in re.findall(r'wa\.me/970599111111\?text=([^"]+)"', self.c.get(path).get_data(as_text=True))]
        texts = [text for text in texts if "هاي فاتورتك" not in text]  # the invoice is a separate button and does carry prices
        self.assertEqual(len(texts), 1, path)
        self.assertNotRegex(texts[0], r"₪|شيكل|مبلغ|حساب|دين|دفع|فاتورة|تذكير|FLEX|رقم|\d\.\d|\b(70|50|20)\b")
        return texts[0]

    def sql(self, *statements):
        with self.m.db() as k:
            for statement in statements:
                k.execute(statement)

    def test_ready(self):
        self.sql("UPDATE orders SET due_date=strftime('%Y-%m-%dT12:00',local_now())")
        self.assertIn("طلبك جاهز للاستلام من مغسلة", self.message("/deliveries"))

    def test_partial(self):
        self.c.post("/orders/1/deliver", data={"deliver_1": "2", "deliver_2": "0", "seen_delivered": "0"})
        self.sql("UPDATE orders SET status='جاهز',due_date=strftime('%Y-%m-%dT12:00',local_now())")
        for path in ("/orders/1", "/deliveries"):  # kilos too: no count
            self.assertIn("استلمت جزء من طلبك، وباقي الطلب جاهز للاستلام من مغسلة", self.message(path))
        self.sql("UPDATE order_items SET delivered_qty=quantity WHERE id=2")
        for left, words in ((1, "قطعة وحدة جاهزة"), (2, "قطعتين جاهزات"), (6, "6 قطع جاهزات"), (12, "12 قطعة جاهزات")):
            self.sql(f"UPDATE order_items SET quantity={left}+2 WHERE id=1")
            for path in ("/orders/1", "/deliveries"):
                self.assertIn(f"وباقي إلك {words} للاستلام من مغسلة", self.message(path))

    def test_debt_reminder(self):
        self.assertIn("منستناك تمرّ علينا", self.message("/debts?all=1"))


if __name__ == "__main__":
    unittest.main()
