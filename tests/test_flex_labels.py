import re
import unittest

from tests import test_flex_partial_delivery


class LabelsTest(unittest.TestCase):
    setUp = test_flex_partial_delivery.PartialDeliveryTest.setUp
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup

    def pdf(self, query=""):
        r = self.c.get("/orders/1/labels.pdf?" + query)
        self.assertEqual((r.status_code, r.mimetype), (200, "application/pdf"))
        sizes = [tuple(round(float(n) * 25.4 / 72, 1) for n in m.split()[2:4]) for m in re.findall(r"/MediaBox \[([^\]]+)\]", r.data.decode("latin-1"))]
        return r.data.count(b"/Type /Page\n"), sizes[0]

    def test_page_counts_pieces(self):
        page = self.c.get("/orders/1/labels").get_data(as_text=True)
        self.assertIn('max="300" value="6"', page)  # five shirts and one for the kilo wash
        self.assertIn("بالكيلو أو بالمتر", page)
        self.assertIn("<details class=\"panel lb-help\" open>", page)
        self.assertIn("/orders/1/labels", self.c.get("/orders/1").get_data(as_text=True))

    def test_files(self):
        self.assertEqual(self.pdf("kind=roll&count=11&width=50&height=20"), (11, (50.0, 20.0)))
        self.assertEqual(self.pdf("kind=a4&sheet=64&count=64"), (1, (210.0, 297.0)))
        self.assertEqual(self.pdf("kind=a4&sheet=64&count=11&start=60")[0], 2)
        self.assertEqual(self.pdf("kind=roll&count=99999")[0], 300)
        for odd in ("count=nan", "count=x&start=-4&sheet=zz", "kind=roll&width=inf&height=0", "kind=roll&width=1e9"):
            self.pdf(odd)

    def test_only_the_name_and_all_of_it(self):
        look = self.c.get("/orders/1/labels/preview?kind=roll").json
        self.assertEqual(" ".join(look["lines"]), "زبون أول ثاني ثالث")
        self.assertEqual((look["width"], look["height"]), (50, 20))
        self.assertLessEqual(look["font"] * len(look["lines"]) * 1.12, 20 - 3)

    def test_remembers_choice_and_next_sticker(self):
        send = lambda **d: self.c.post("/labels/setup", data={"kind": "a4", "sheet": "64", "count": "11", "start": "1", **d}).json["next"]
        self.assertEqual(send(printed="0"), 1)
        self.assertEqual(send(printed="1"), 12)
        self.assertIn('"start": 12', self.c.get("/orders/1/labels").get_data(as_text=True))
        self.assertEqual(send(printed="1", start="60"), 7)  # carries on to the second sheet
        self.assertEqual(send(printed="1", start="54"), 1)  # sheet finished
        self.assertNotIn("lb-help\" open", self.c.get("/orders/1/labels").get_data(as_text=True))

    def test_private(self):
        other = self.m.app.test_client()
        self.assertEqual(other.get("/orders/1/labels").status_code, 302)
        self.signup(other, "599000002")
        for path in ("/orders/1/labels", "/orders/1/labels.pdf", "/orders/1/labels/preview"):
            self.assertEqual(other.get(path).status_code, 404)


if __name__ == "__main__":
    unittest.main()
