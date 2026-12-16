import os
import tempfile
import unittest
from unittest.mock import patch
from activity import settings,record,rows
class ActivityTests(unittest.TestCase):
    def test_opt_in_and_disable(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(d,"test.db")}):
            record(1,2,"message",100)
            self.assertEqual(rows(1)[0],{})
            settings(1,123)
            record(1,2,"message",200)
            record(1,2,"message",100)
            self.assertEqual(rows(1)[0],{2:{"message":200}})
            self.assertEqual(rows(2)[0],{})
            settings(1,0)
            self.assertEqual(rows(1)[0],{})
