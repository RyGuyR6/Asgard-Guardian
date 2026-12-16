import unittest
from role_management import ASSIGNABLE, POLICY, policy_permissions

class PolicyTests(unittest.TestCase):
    def test_owner_excluded(self):
        self.assertNotIn("Allfather", ASSIGNABLE)
    def test_no_admin_or_role_management(self):
        for name in POLICY:
            p = policy_permissions(name)
            self.assertEqual(p.administrator, name == "Jarl")
            self.assertFalse(p.manage_roles)
    def test_member_no_grants(self):
        for name in ("Resident", "Einherjar", "New Arrival"):
            self.assertEqual(policy_permissions(name).value, 0)
    def test_moderator(self):
        self.assertTrue(policy_permissions("Valkyrie").moderate_members)
