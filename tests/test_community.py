import unittest
import tempfile
import os
from unittest.mock import patch
from community import create, enter, draw

class CommunityTests(unittest.TestCase):
    def test_giveaway(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(d,"test.db")}):
            key=create(1,"Prize",100)
            self.assertTrue(enter(1,key,7,90))
            self.assertTrue(enter(1,key,7,91))
            self.assertFalse(enter(2,key,8,90))
            self.assertFalse(enter(1,key,8,100))
            with self.assertRaises(ValueError):
                draw(1,key,99)
            self.assertEqual(draw(1,key,100),"7")
            self.assertEqual(draw(1,key,101),"7")
