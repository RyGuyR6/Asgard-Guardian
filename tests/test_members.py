import unittest
import tempfile
import os
from unittest.mock import patch
from members import config, safe_default

class MemberTests(unittest.TestCase):
    def test_config_persists_and_isolated(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"DATABASE_PATH":os.path.join(d,"test.db")}):
            self.assertEqual(config(1),(None,None,None))
            config(1,("10","20","30"))
            self.assertEqual(config(1),(10,20,30))
            self.assertEqual(config(2),(None,None,None))
            config(1,(None,None,None))
            self.assertEqual(config(1),(None,None,None))
    def test_missing_role(self):
        self.assertFalse(safe_default(None,None))
