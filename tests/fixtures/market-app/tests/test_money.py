import unittest

from market import money


class MoneyTest(unittest.TestCase):
    def test_percent_rounds_down(self):
        self.assertEqual(money.percent_of(999, 10), 99)

    def test_fmt(self):
        self.assertEqual(money.fmt(13500), "$135.00")
        self.assertEqual(money.fmt(-5), "-$0.05")
