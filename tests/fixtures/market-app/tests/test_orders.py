import unittest

from market import auth, orders
from tests.helpers import fresh


class OrdersTest(unittest.TestCase):
    def test_place_order_totals(self):
        conn = fresh()
        o = orders.place_order(conn, auth.Session(2), [{"product_id": 1, "quantity": 10}], "2026-01-01T00:00:00Z")
        self.assertEqual(o["total_cents"], 10260)
        self.assertEqual(orders.history(conn, 2)[0]["id"], o["id"])

    def test_out_of_stock(self):
        with self.assertRaises(orders.OutOfStock):
            orders.place_order(fresh(), auth.Session(2), [{"product_id": 4, "quantity": 1}], "2026-01-01T00:00:00Z")

    def test_audit_has_ids_only(self):
        with self.assertLogs("market.audit", level="INFO") as cm:
            orders.place_order(fresh(), auth.Session(2), [{"product_id": 1, "quantity": 1}], "2026-01-01T00:00:00Z")
        self.assertNotIn("@", " ".join(cm.output))
