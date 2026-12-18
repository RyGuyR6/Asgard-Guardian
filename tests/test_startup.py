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

    def test_sensitive_commands_allow_owner_and_administrators_only_in_configured_guild(self):
        env = dict(os.environ, DISCORD_GUILD_ID="123456789012345678")
        code = """from types import SimpleNamespace
import bot
guild=SimpleNamespace(owner_id=42)
def interaction(user_id, admin=False, guild_id=None):
    member=SimpleNamespace(id=user_id, guild_permissions=SimpleNamespace(administrator=admin))
    return SimpleNamespace(guild_id=bot.GUILD_ID if guild_id is None else guild_id, guild=guild, user=member)
assert bot.is_authorized_server_admin(interaction(42))
assert bot.is_authorized_server_admin(interaction(99, admin=True))
assert not bot.is_authorized_server_admin(interaction(99))
assert not bot.is_authorized_server_admin(interaction(42, guild_id=999))
"""
        subprocess.run([sys.executable, "-c", code], env=env, check=True, timeout=30)
