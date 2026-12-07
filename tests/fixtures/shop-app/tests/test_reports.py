import unittest

from shop import db, reports


class ReportsTest(unittest.TestCase):
    def test_order_totals(self):
        conn = db.connect()
        db.seed(conn, n_orders=2, items_per_order=2)
        self.assertEqual(reports.order_totals(conn), [(1, 250 + 1000), (2, 250 + 1000)])
