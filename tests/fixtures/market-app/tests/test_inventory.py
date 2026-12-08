import unittest

from market import inventory
from tests.helpers import fresh


class InventoryTest(unittest.TestCase):
    def test_available(self):
        conn = fresh()
        self.assertTrue(inventory.available(conn, 1, 100))
        self.assertFalse(inventory.available(conn, 1, 101))
        self.assertFalse(inventory.available(conn, 4, 1))
