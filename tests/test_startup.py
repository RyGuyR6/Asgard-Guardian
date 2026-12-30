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

    def test_guardian_setup_constructs_dispatchable_panel_inside_event_loop(self):
        # Import bot synchronously, as production does, then start its actual hook.
        # No Discord connection or scheduled worker is started.
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            env=dict(os.environ, DISCORD_GUILD_ID="123456789012345678", DATABASE_PATH=temp+"/guardian.db")
            code="""import asyncio
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import bot
from voice_rooms import store
assert not hasattr(bot.client, 'room_panel')
store('CREATE TABLE IF NOT EXISTS voice_panel (guild TEXT PRIMARY KEY, channel TEXT, message TEXT)')
store('INSERT INTO voice_panel VALUES (?,?,?)',(str(bot.GUILD_ID),'123','456'))
async def check():
    bot.client._connection.user=SimpleNamespace(id=99)
    with ExitStack() as stack:
        stack.enter_context(patch.object(bot.tree,'sync',new=AsyncMock(return_value=[])))
        stack.enter_context(patch.object(bot.watchdog,'start'))
        for _,_,worker in bot.WORKERS:stack.enter_context(patch.object(worker,'start'))
        await bot.client.setup_hook()
    panel=bot.client.room_panel
    assert panel.is_persistent() and panel.is_dispatching()
    assert bot.client._connection._view_store.is_message_tracked(456)
    item=panel.children[0]
    response=SimpleNamespace(is_done=lambda:False,send_message=AsyncMock())
    i=SimpleNamespace(guild_id=999,channel_id=123,message=SimpleNamespace(id=456,author=SimpleNamespace(id=99)),data={},response=response)
    task=panel._dispatch_item(item,i)
    assert task is not None, 'import-time View would silently discard the interaction'
    await task
    response.send_message.assert_awaited_once()
asyncio.run(check())
"""
            subprocess.run([sys.executable,"-c",code],env=env,check=True,timeout=30)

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
