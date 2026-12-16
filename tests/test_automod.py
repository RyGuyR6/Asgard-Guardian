import unittest
import discord
from automod import specifications

class AutoModTests(unittest.TestCase):
    def test_native_triggers(self):
        rules=specifications()
        self.assertEqual(len(rules),3)
        self.assertEqual(rules["Asgard Guardian | Spam"].type,discord.AutoModRuleTriggerType.spam)
        self.assertEqual(rules["Asgard Guardian | Mentions"].mention_limit,5)
        self.assertTrue(rules["Asgard Guardian | Slurs"].presets.slurs)
