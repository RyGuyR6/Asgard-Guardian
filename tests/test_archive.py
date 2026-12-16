import unittest
from archive import selected

class ArchiveTests(unittest.TestCase):
    def test_selection(self):
        row = {"id": 1, "type": 0, "name": "general"}
        self.assertEqual(selected({"channels":[row]}, "1"), [row])
    def test_protected(self):
        with self.assertRaises(ValueError):
            selected({"channels":[{"id":1,"type":0,"name":"cheater-watch"}]}, "1")
    def test_unsupported(self):
        with self.assertRaises(ValueError):
            selected({"channels":[{"id":1,"type":4,"name":"category"}]}, "1")
