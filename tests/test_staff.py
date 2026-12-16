import unittest
from types import SimpleNamespace
from staff import overwrites

class StaffTests(unittest.TestCase):
    def test_private_defaults(self):
        guild=SimpleNamespace(default_role=1,me=2)
        result=overwrites(guild)
        self.assertIs(result[1].view_channel,False)
        self.assertIs(result[2].view_channel,True)
        self.assertEqual(len(result),2)
    def test_missing_bot(self):
        with self.assertRaises(ValueError):
            overwrites(SimpleNamespace(me=None))
