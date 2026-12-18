import os
import subprocess
import sys
import unittest


class StartupTests(unittest.TestCase):
    def test_register_commands_offline(self):
        env = dict(os.environ, DISCORD_GUILD_ID="123456789012345678")
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import bot; names={c.name for c in bot.tree.get_commands(guild=bot.GUILD)}; assert {'update','changelog','patchnotes','communitypost','health','version'} <= names; patchnotes=next(c for c in bot.tree.get_commands(guild=bot.GUILD) if c.name=='patchnotes'); assert {'configure','preview','status'} <= {c.name for c in patchnotes.commands}; community=next(c for c in bot.tree.get_commands(guild=bot.GUILD) if c.name=='communitypost'); assert {'welcome','rules','status'} <= {c.name for c in community.commands}",
            ],
            env=env,
            check=True,
            timeout=30,
        )

    def test_sensitive_commands_require_actual_configured_owner(self):
        env = dict(os.environ, DISCORD_GUILD_ID="123456789012345678")
        code = """from types import SimpleNamespace
import bot
guild=SimpleNamespace(owner_id=42)
def interaction(user_id, admin=False):
    return SimpleNamespace(guild_id=bot.GUILD_ID, guild=guild, user=SimpleNamespace(id=user_id), permissions=SimpleNamespace(administrator=admin))
assert bot.is_configured_guild_owner(interaction(42))
assert not bot.is_configured_guild_owner(interaction(99, admin=True))
assert not bot.is_configured_guild_owner(SimpleNamespace(guild_id=999, guild=guild, user=SimpleNamespace(id=42)))
"""
        subprocess.run([sys.executable, "-c", code], env=env, check=True, timeout=30)
