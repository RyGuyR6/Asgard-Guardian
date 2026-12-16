import unittest
from types import SimpleNamespace
from roles import ROLES, plan, fingerprint

class RoleTests(unittest.TestCase):
    def test_existing_case_insensitive(self):
        rows = plan([SimpleNamespace(name="jarl", id=42)])
        self.assertEqual(rows[1][2], [42])
    def test_unique(self):
        self.assertEqual(len(ROLES), len({n.casefold() for n,c in ROLES}))
    def test_code_changes(self):
        self.assertNotEqual(fingerprint(1, plan([])), fingerprint(1, plan([SimpleNamespace(name="Jarl", id=42)])))
    def test_guild_bound(self):
        self.assertNotEqual(fingerprint(1, plan([])), fingerprint(2, plan([])))
