import unittest

from market import cart
from tests.helpers import fresh


class CartTest(unittest.TestCase):
    def test_parse_quantity(self):
        self.assertEqual(cart.parse_quantity("3"), 3)
        for bad in (0, 100, "abc", True, None):
            with self.assertRaises(ValueError):
                cart.parse_quantity(bad)

    def test_unknown_product(self):
        with self.assertRaises(ValueError):
            cart.build_lines(fresh(), [{"product_id": 99, "quantity": 1}])
