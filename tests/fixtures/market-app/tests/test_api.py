import unittest

from market import api, auth
from tests.helpers import fresh


class ApiTest(unittest.TestCase):
    def test_order_flow(self):
        conn = fresh()
        r = api.post_order(conn, auth.Session(2), {"items": [{"product_id": 1, "quantity": "2"}]})
        self.assertEqual(r["status"], 201)
        self.assertEqual(api.get_my_orders(conn, auth.Session(2), {})["body"]["orders"][0]["id"], r["body"]["id"])

    def test_errors(self):
        conn = fresh()
        self.assertEqual(api.post_order(conn, None, {})["status"], 401)
        self.assertEqual(api.post_order(conn, auth.Session(2), {"items": [{"product_id": 1, "quantity": "x"}]})["status"], 400)
        self.assertEqual(api.post_order(conn, auth.Session(2), {"items": [{"product_id": 4, "quantity": 1}]})["status"], 409)

    def test_admin_revenue_requires_admin(self):
        conn = fresh()
        self.assertEqual(api.get_admin_revenue(conn, auth.Session(2), {})["status"], 403)
        self.assertEqual(api.get_admin_revenue(conn, auth.Session(1, "admin"), {})["status"], 200)

    def test_listing(self):
        self.assertEqual(len(api.get_listing(fresh(), None, {})["body"]["products"]), 5)
