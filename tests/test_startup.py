import os
import subprocess
import sys
import unittest
class StartupTests(unittest.TestCase):
    def test_register_commands_offline(self):
        env=dict(os.environ,DISCORD_GUILD_ID="123456789012345678")
        subprocess.run([sys.executable,"-c","import bot; names={c.name for c in bot.tree.get_commands(guild=bot.GUILD)}; assert {'update','changelog','patchnotes','health','version'} <= names"],env=env,check=True,timeout=30)
