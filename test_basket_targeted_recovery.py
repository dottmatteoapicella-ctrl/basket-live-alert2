import unittest
from basket_recovery import target, target_rows

class TargetTests(unittest.TestCase):
    def test_rotation(self):
        rows = [{"game_code":"m1","created_at":"2026-11-24"}, {"game_code":"m2","created_at":"2026-11-25"}]
        state = {}
        self.assertEqual(target(state, rows), "m1")
        state["target_attempts"]["m1"] = "2026-11-30"
        self.assertEqual(target(state, rows), "m2")
    def test_invalid(self):
        self.assertIsNone(target({}, [{"game_code":"../bad"},{"game_code":"m1","finalized":True}]))
    def test_identity(self):
        self.assertEqual(target_rows({"success":True,"data":{"code":"m2"}}, "m1"), [])
        self.assertEqual(target_rows({"success":True,"data":{"code":"m1"}}, "m1"), [{"code":"m1"}])
    def test_shape(self):
        with self.assertRaises(ValueError):
            target_rows({"success":True,"data":[]}, "m1")
