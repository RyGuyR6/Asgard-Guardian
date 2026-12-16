import unittest
import tempfile
import os
from unittest.mock import patch
from moderation import warnings

class ModerationTests(unittest.TestCase):
    def test_warning_isolation(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(d,"test.db")}):
            self.assertEqual(warnings(1,2),[])
            warnings(1,2,(3,"test"))
            self.assertEqual(warnings(1,2)[0][1],"test")
            self.assertEqual(warnings(2,2),[])
            self.assertEqual(warnings(1,3),[])
