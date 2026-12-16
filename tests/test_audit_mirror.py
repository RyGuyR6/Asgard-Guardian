import os
import tempfile
import unittest
from unittest.mock import patch
from audit_mirror import state,describe
import discord

class AuditTests(unittest.TestCase):
    def test_cursor_persistence(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ,{"DATABASE_PATH":os.path.join(directory,"test.db")}):
            self.assertEqual(state(1),(0,0))
            state(1,(123,456))
            self.assertEqual(state(1),(123,456))
            self.assertEqual(state(2),(0,0))
            state(1,(123,789))
            self.assertEqual(state(1),(123,789))
    def test_permissions(self):
        self.assertIn("administrator",describe(discord.Permissions(administrator=True)))
