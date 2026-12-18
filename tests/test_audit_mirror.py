import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from audit_mirror import state, describe, render, target_label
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
        self.assertIn("**Target:** Not provided", embed.description)

    def test_render_unresolved_target_is_readable(self):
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
        self.assertIn("Channel ID 456 (not resolved)", embed.description)

    def test_resolved_member_is_not_mislabeled_as_channel(self):
        entry = SimpleNamespace(target_type=SimpleNamespace(name="user"))
        target = SimpleNamespace(id=456, name="Apollo")
        self.assertEqual(target_label(entry, target, 456, "Member Join"), "User: Apollo (ID 456)")

    def test_channel_delete_formats_changes_for_mobile(self):
        entry = SimpleNamespace(
            action=SimpleNamespace(name="channel_delete"),
            created_at=discord.utils.utcnow(),
            user=SimpleNamespace(name="Guardian", display_name="Guardian"),
            user_id=123,
            _target_id=456,
            target=SimpleNamespace(id=456),
            reason="Guardian empty temporary room",
            before={"name": "RyGuy • Room", "bitrate": 64000, "type": "voice", "user_limit": 0},
            after={},
            id=789,
        )
        embed = render(entry)
        self.assertEqual(embed.title, "Channel Delete")
        self.assertIn("**Target:** Channel ID 456 (not resolved)", embed.description)
        changes = embed.fields[0].value
        self.assertIn("**Bitrate:** 64 kbps → Removed", changes)
        self.assertIn("**User limit:** Unlimited → Removed", changes)
        self.assertNotIn("<Object id=", changes)
