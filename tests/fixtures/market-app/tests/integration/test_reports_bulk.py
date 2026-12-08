"""Integration test against a simulated reports bulk (fixture: the sleep stands in for sandbox round-trips)."""
import time
import unittest

from market import db, reports, repo


class ReportsBulkIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        time.sleep(4)  # simulated sandbox start-up and round-trips

    def test_round_trip(self):
        conn = db.connect()
        db.seed(conn, products=50, users=5)
        for i in range(2000):
            repo.insert_order(conn, 2 + i % 3, "PAID" if i % 2 else "NEW", 0, [(1 + i % 50, 1 + i % 3, 1000)], "2026-01-01T00:00:00Z")
        self.assertEqual(sum(reports.revenue_by_status(conn).values()), sum((1 + i % 3) * 1000 for i in range(2000)))
