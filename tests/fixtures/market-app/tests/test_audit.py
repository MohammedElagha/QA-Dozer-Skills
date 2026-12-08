import unittest

from market import audit


class AuditTest(unittest.TestCase):
    def test_record_logs_fields(self):
        with self.assertLogs("market.audit", level="INFO") as cm:
            audit.record("x", order_id=1)
        self.assertIn('"order_id": 1', cm.output[0])
