import os
import unittest

from shop import admin, auth


class AdminTest(unittest.TestCase):
    def test_export_requires_token(self):
        os.environ["SHOP_ADMIN_TOKEN"] = "test-only-token"
        with self.assertRaises(auth.Forbidden):
            admin.export_orders({"token": "wrong"})
        self.assertEqual(admin.export_orders({"token": "test-only-token"})["status"], 200)
