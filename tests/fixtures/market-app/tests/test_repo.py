import unittest

from market import repo
from tests.helpers import fresh


class RepoTest(unittest.TestCase):
    def test_products_and_stock(self):
        conn = fresh()
        self.assertEqual(len(repo.list_products(conn)), 5)
        self.assertEqual(repo.stock_for(conn, 4), 0)
        self.assertEqual(repo.stock_levels(conn)[1], 100)

    def test_insert_and_history(self):
        conn = fresh()
        oid = repo.insert_order(conn, 2, "NEW", 1000, [(1, 1, 1000)], "2026-01-01T00:00:00Z")
        self.assertEqual(repo.orders_for_user(conn, 2)[0]["id"], oid)
        self.assertEqual(repo.orders_for_user(conn, 3), [])
