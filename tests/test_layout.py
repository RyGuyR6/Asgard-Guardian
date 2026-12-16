import unittest
from layout import LAYOUT, STAFF, THEME

class LayoutTests(unittest.TestCase):
    def test_unique_names(self):
        names = [name for _, texts, voices in LAYOUT for name in texts+voices]
        self.assertEqual(len(names), len(set(names)))
    def test_staff_deferred(self):
        self.assertNotIn(STAFF[0], [x[0] for x in LAYOUT])
    def test_theme(self):
        self.assertEqual(THEME, 0x9333EA)
