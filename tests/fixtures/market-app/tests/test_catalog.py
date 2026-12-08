import unittest

from market import catalog
from tests.helpers import fresh


class CatalogTest(unittest.TestCase):
    def test_listing_flags_stock(self):
        listing = catalog.product_listing(fresh())
        self.assertEqual([p["in_stock"] for p in listing], [True, True, True, False, True])
