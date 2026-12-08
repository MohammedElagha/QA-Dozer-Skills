import unittest

from market import auth


class AuthTest(unittest.TestCase):
    def test_require_role(self):
        auth.require_role(auth.Session(1, "admin"), "admin")
        with self.assertRaises(auth.Forbidden):
            auth.require_role(auth.Session(2), "admin")
        with self.assertRaises(auth.Forbidden):
            auth.require_role(None, "admin")
