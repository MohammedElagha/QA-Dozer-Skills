"""Integration test against a simulated accounts sync (fixture: the sleep stands in for sandbox round-trips)."""
import time
import unittest

from market import db, repo


class AccountsSyncIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        time.sleep(4)  # simulated sandbox start-up and round-trips

    def test_round_trip(self):
        conn = db.connect()
        db.seed(conn, users=40)
        self.assertEqual(repo.get_user(conn, 40)["role"], "customer")
