import unittest

from market import reports, repo
from tests.helpers import fresh


class ReportsTest(unittest.TestCase):
    def test_revenue_by_status(self):
        conn = fresh()
        repo.insert_order(conn, 2, "NEW", 0, [(1, 3, 1000), (2, 1, 2000)], "2026-01-01T00:00:00Z")
        repo.insert_order(conn, 3, "PAID", 0, [(1, 2, 1000)], "2026-01-02T00:00:00Z")
        self.assertEqual(reports.revenue_by_status(conn), {"NEW": 5000, "PAID": 2000})

    def test_top_products(self):
        conn = fresh()
        repo.insert_order(conn, 2, "NEW", 0, [(1, 3, 1000), (2, 1, 2000)], "2026-01-01T00:00:00Z")
        self.assertEqual(reports.top_products(conn, 1), [(1, 3)])
