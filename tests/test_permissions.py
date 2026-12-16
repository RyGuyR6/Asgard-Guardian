import unittest
from types import SimpleNamespace
import discord
from permissions import approval,target_permissions

class PermissionTests(unittest.TestCase):
    def test_policy(self):
        role=SimpleNamespace(id=1,name="Jarl",position=2,permissions=discord.Permissions.none())
        desired=target_permissions(role)
        self.assertTrue(desired.administrator)
        self.assertFalse(desired.manage_channels)
        self.assertFalse(desired.manage_roles)
        self.assertNotEqual(approval(1,role,desired.value),approval(2,role,desired.value))
        role.name="Valkyrie"
        role.permissions=discord.Permissions(administrator=True)
        with self.assertRaises(ValueError):
            target_permissions(role)
