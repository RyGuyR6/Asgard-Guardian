import unittest
from types import SimpleNamespace
import discord
from staff_access import eligible
from role_management import policy_permissions

class StaffAccessTests(unittest.TestCase):
    def test_policy(self):
        self.assertTrue(eligible(SimpleNamespace(name="Valkyrie",permissions=policy_permissions("Valkyrie"))))
        self.assertFalse(eligible(SimpleNamespace(name="Jarl",permissions=discord.Permissions(administrator=True))))
        self.assertFalse(eligible(SimpleNamespace(name="Resident",permissions=discord.Permissions.none())))
