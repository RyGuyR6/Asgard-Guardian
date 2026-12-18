import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from audit_mirror import state, describe, render
import discord


class BrokenTargetEntry:
    action = SimpleNamespace(name="member_update")
    created_at = discord.utils.utcnow()
    user = None
    user_id = None
    _target_id = None
    reason = None
    before = {}
    after = {}
    id = 789

    @property
    def target(self):
        raise TypeError("Audit entry has no target ID")


class AuditTests(unittest.TestCase):
    def test_cursor_persistence(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"DATABASE_PATH": os.path.join(directory, "test.db")}):
            self.assertEqual(state(1), (0, 0))
            state(1, (123, 456))
            self.assertEqual(state(1), (123, 456))
            self.assertEqual(state(2), (0, 0))
            state(1, (123, 789))
            self.assertEqual(state(1), (123, 789))

    def test_permissions(self):
        self.assertIn("administrator", describe(discord.Permissions(administrator=True)))

    def test_render_missing_target_does_not_raise(self):
        embed = render(BrokenTargetEntry())
        target = next(field.value for field in embed.fields if field.name == "Target")
        self.assertEqual(target, "No target was provided for this audit entry.")

    def test_render_unresolved_target_id(self):
        entry = SimpleNamespace(
            action=SimpleNamespace(name="channel_delete"),
            created_at=discord.utils.utcnow(),
            user=None,
            user_id=123,
            _target_id=456,
            target=None,
            reason=None,
            before={},
            after={},
            id=789,
        )
        embed = render(entry)
        target = next(field.value for field in embed.fields if field.name == "Target")
        self.assertEqual(target, "Unresolved target (ID 456)")
