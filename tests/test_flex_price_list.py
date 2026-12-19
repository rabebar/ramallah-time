import unittest

from tests import test_flex_partial_delivery


class PriceListTest(unittest.TestCase):
    setUp = test_flex_partial_delivery.PartialDeliveryTest.setUp
    tearDown = test_flex_partial_delivery.PartialDeliveryTest.tearDown
    signup = test_flex_partial_delivery.PartialDeliveryTest.signup

    def rows(self, business_id=1):
        with self.m.db() as k:
            return [tuple(r) for r in k.execute("SELECT id,name,treatment,price FROM services WHERE business_id IS ? ORDER BY id", (business_id,))]

    def test_delete_one_many_and_restore(self):
        before, shared = self.rows(), self.rows(None)
        with self.m.db() as k:
            k.execute("UPDATE order_items SET service_id=? WHERE id=1", (before[0][0],))
            k.execute("UPDATE services SET price=77 WHERE id=?", (before[5][0],))
            order = [tuple(r) for r in k.execute("SELECT * FROM order_items")]
        self.c.post("/settings/services/delete", data={"service_id": before[0][0]})
        self.assertEqual(len(self.rows()), len(before) - 1)
        self.c.post("/settings/services/delete", data={"service_id": [r[0] for r in before[1:5]]})
        self.assertEqual(len(self.rows()), len(before) - 5)
        self.c.post("/settings/services/delete", data={})
        self.c.post("/settings/services/delete", data={"service_id": ["x", "-1"]})
        self.assertEqual(len(self.rows()), len(before) - 5)
        with self.m.db() as k:
            self.assertEqual([tuple(r) for r in k.execute("SELECT * FROM order_items")], order)
        self.assertEqual(self.c.get("/orders/1").status_code, 200)
        self.m.init_db()  # a new deploy must not bring deleted services back
        self.assertEqual(len(self.rows()), len(before) - 5)
        self.c.post("/settings/services/restore")
        after = self.rows()
        self.assertEqual({r[1:3] for r in after}, {r[1:3] for r in before})
        self.assertEqual([r for r in after if r[0] == before[5][0]][0][3], 77)
        count = len(after)
        self.c.post("/settings/services/restore")
        self.assertEqual(len(self.rows()), count)
        self.assertEqual(self.rows(None), shared)

    def test_empty_list_still_works(self):
        self.c.post("/settings/services/delete", data={"service_id": [r[0] for r in self.rows()]})
        self.assertEqual(self.rows(), [])
        for url in ("/settings/services", "/?customer=1&new_order=1"):
            self.assertEqual(self.c.get(url).status_code, 200)

    def test_cannot_delete_another_laundrys_or_the_shared_list(self):
        other = self.m.app.test_client()
        self.signup(other, "599000002")
        mine, shared = self.rows(), self.rows(None)
        self.assertEqual(other.post("/settings/services/delete", data={"service_id": mine[0][0]}).status_code, 404)
        self.assertEqual(self.c.post("/settings/services/delete", data={"service_id": shared[0][0]}).status_code, 404)
        self.assertEqual((self.rows(), self.rows(None)), (mine, shared))


if __name__ == "__main__":
    unittest.main()
