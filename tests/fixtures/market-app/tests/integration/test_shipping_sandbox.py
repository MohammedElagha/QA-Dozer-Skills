"""Integration test against a simulated shipping sandbox (fixture: the sleep stands in for sandbox round-trips)."""
import time
import unittest

from market import shipping


class ShippingSandboxIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        time.sleep(4)  # simulated sandbox start-up and round-trips

    def test_round_trip(self):
        self.assertEqual(shipping.shipping_cents(25000, "international"), 37500)
