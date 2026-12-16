import unittest
from security import role_findings

class SecurityTests(unittest.TestCase):
    def test_missing_roles_and_admin(self):
        findings=role_findings([],None,False)
        self.assertEqual(len(findings),7)
        self.assertIn("Guardian lacks Administrator.",findings)
    def test_missing_roles_with_admin(self):
        self.assertEqual(len(role_findings([],None,True)),6)
