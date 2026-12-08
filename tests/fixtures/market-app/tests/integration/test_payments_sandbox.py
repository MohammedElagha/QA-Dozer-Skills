"""Integration test against a simulated payments sandbox (fixture: the sleep stands in for sandbox round-trips)."""
import time
import unittest

from market import money


class PaymentsSandboxIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        time.sleep(4)  # simulated sandbox start-up and round-trips

    def test_round_trip(self):
        self.assertEqual(money.fmt(123456), "$1234.56")
