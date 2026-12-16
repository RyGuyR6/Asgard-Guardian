import unittest
import tempfile
import os
from unittest.mock import patch
from raid import record_join, settings

class RaidTests(unittest.TestCase):
    def test_threshold_dedup_cooldown_and_isolation(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(d,"test.db")}):
            self.assertIsNone(settings(1))
            self.assertEqual(record_join(1,10,100,3,60),(1,False))
            self.assertEqual(record_join(1,10,101,3,60),(1,False))
            self.assertEqual(record_join(1,11,102,3,60),(2,False))
            self.assertEqual(record_join(1,12,103,3,60),(3,True))
            self.assertEqual(record_join(1,13,104,3,60),(4,False))
            self.assertEqual(record_join(2,10,104,3,60),(1,False))
            self.assertEqual(record_join(1,14,200,3,60),(1,False))
