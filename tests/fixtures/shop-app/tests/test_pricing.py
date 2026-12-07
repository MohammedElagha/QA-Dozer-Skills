import unittest

from shop import pricing


class PricingTest(unittest.TestCase):
    def test_no_discount_small_order(self):
        self.assertEqual(pricing.total(1000, 2), 2000)

    def test_discount_large_order(self):
        self.assertEqual(pricing.total(5000, 3), 13500)

    def test_quantity_validation(self):
        with self.assertRaises(ValueError):
            pricing.subtotal(100, 0)


if __name__ == "__main__":
    unittest.main()
