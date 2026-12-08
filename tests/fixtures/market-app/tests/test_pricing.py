import unittest

from market import pricing


class PricingTest(unittest.TestCase):
    def test_no_tier_below_ten(self):
        self.assertEqual(pricing.line_total(1000, 9), 9000)

    def test_five_percent_tier(self):
        self.assertEqual(pricing.line_total(1000, 10), 9500)

    def test_ten_percent_tier(self):
        self.assertEqual(pricing.line_total(1000, 60), 54000)

    def test_tax_on_discounted_subtotal(self):
        self.assertEqual(pricing.order_total([(1000, 10)]),
                         {"subtotal_cents": 9500, "tax_cents": 760, "total_cents": 10260})
