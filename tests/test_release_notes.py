import os
import tempfile
import unittest
from unittest.mock import patch
from release_notes import state
class ReleaseTests(unittest.TestCase):
    def test_state(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(d,"test.db")}):
            self.assertEqual(state(1),(0,""))
            state(1,(123,"abc"))
            self.assertEqual(state(1),(123,"abc"))
            self.assertEqual(state(2),(0,""))
