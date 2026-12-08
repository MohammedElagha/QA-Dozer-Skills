import unittest

from market import shipping


class ShippingTest(unittest.TestCase):
    def test_per_started_kg(self):
        self.assertEqual(shipping.shipping_cents(1, "domestic"), 500)
        self.assertEqual(shipping.shipping_cents(1001, "domestic"), 1000)
        self.assertEqual(shipping.shipping_cents(2000, "international"), 3000)

    def test_unknown_zone(self):
        with self.assertRaises(ValueError):
            shipping.shipping_cents(1, "moon")
