"""Real discord.py ViewStore dispatch; no gateway, tokens, or Discord writes."""
import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord import app_commands
from voice_rooms import PANEL_IDS, LONGHOUSE, register, store

GUILD=123456789012345678
CHANNEL=234567890123456789
MESSAGE=345678901234567890
BOT=456789012345678901
ROOM=567890123456789012
OWNER=678901234567890123

class PersistentPanelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env=patch.dict(os.environ,{"DATABASE_PATH":self.tmp.name+"/test.db"})
        env.start();self.addCleanup(env.stop)
        store("CREATE TABLE IF NOT EXISTS voice_panel (guild TEXT PRIMARY KEY, channel TEXT, message TEXT)")
        store("INSERT INTO voice_panel VALUES (?,?,?)",(str(GUILD),str(CHANNEL),str(MESSAGE)))
        store("INSERT INTO voice_rooms VALUES (?,?,?,?)",(str(GUILD),str(ROOM),str(OWNER),"99"))

    def factory(self):
        # The production module registers commands synchronously before Client.run.
        client=discord.Client(intents=discord.Intents.default())
        client._connection.user=SimpleNamespace(id=BOT)
        tree=app_commands.CommandTree(client)
        _,_,factory=register(client,tree,discord.Object(id=GUILD),AsyncMock(return_value=False))
        return client,factory

    def interaction(self,action="info",owner=OWNER,guild=GUILD,message=MESSAGE,channel=CHANNEL,author=BOT):
        room=MagicMock(spec=discord.VoiceChannel)
        room.id=ROOM;room.category_id=99;room.category=SimpleNamespace(name=LONGHOUSE)
        room.name="Player room";room.members=[];room.user_limit=4;room.bitrate=128000;room.edit=AsyncMock()
        member=MagicMock(spec=discord.Member);member.id=owner;member.voice=SimpleNamespace(channel=room)
        response=SimpleNamespace(defer=AsyncMock(),send_message=AsyncMock(),send_modal=AsyncMock(),is_done=lambda:False)
        i=SimpleNamespace(guild_id=guild,channel_id=channel,user=member,message=SimpleNamespace(id=message,author=SimpleNamespace(id=author)),
                          response=response,followup=SimpleNamespace(send=AsyncMock()),data={"custom_id":"guardian:room:"+action},type=discord.InteractionType.component)
        return i,room

    def test_restart_dispatches_persisted_buttons_with_actual_discord_view_store(self):
        for _ in range(2):
            client,factory=self.factory()
            async def check():
                panel=factory()  # create INSIDE the loop, not module import
                self.assertTrue(panel.install_persistent())
                self.assertTrue(panel.is_persistent())
                self.assertEqual({x.custom_id for x in panel.children},PANEL_IDS)
                for action in ("info","rename","limit","transfer"):
                    i,_=self.interaction(action)
                    client._connection._view_store.dispatch_view(2,i.data["custom_id"],i)
                    await asyncio.sleep(.03)
                    if action=="info":
                        i.response.defer.assert_awaited_once_with(ephemeral=True)
                        self.assertIn("Player room",i.followup.send.await_args.args[0])
                    else:
                        i.response.send_modal.assert_awaited_once()
                    i.response.send_message.assert_not_awaited()
            asyncio.run(check())

    def test_exact_panel_and_owned_room_gates(self):
        client,factory=self.factory()
        async def check():
            panel=factory();self.assertTrue(panel.install_persistent())
            for opts in ({"guild":999},{"message":999},{"channel":999},{"author":999}):
                i,_=self.interaction(**opts)
                self.assertFalse(await panel.interaction_check(i))
                i.response.send_message.assert_awaited_once()
            i,room=self.interaction("info",owner=999)
            client._connection._view_store.dispatch_view(2,i.data["custom_id"],i)
            await asyncio.sleep(.03)
            i.response.defer.assert_awaited_once_with(ephemeral=True)
            self.assertIn("Join your own",i.followup.send.await_args.args[0]);room.edit.assert_not_awaited()
            # A modal opened by a member does not authorize changes; owner is rechecked after defer.
            i,room=self.interaction("rename",owner=999)
            client._connection._view_store.dispatch_view(2,i.data["custom_id"],i)
            await asyncio.sleep(.03)
            modal=i.response.send_modal.await_args.args[0]
            await modal.on_submit(i)
            self.assertIn("Room ownership changed",i.followup.send.await_args.args[0]);room.edit.assert_not_awaited()
            i,room=self.interaction("rename")
            client._connection._view_store.dispatch_view(2,i.data["custom_id"],i)
            await asyncio.sleep(.03)
            modal=i.response.send_modal.await_args.args[0];modal.value._value="Updated room"
            await modal.on_submit(i)
            room.edit.assert_awaited_once_with(name="Updated room",reason="Guardian room owner rename")
        asyncio.run(check())

    def test_missing_binding_does_not_dispatch_unconfigured_panel(self):
        store("DELETE FROM voice_panel")
        client,factory=self.factory()
        async def check():
            panel=factory();self.assertFalse(panel.install_persistent())
            i,_=self.interaction()
            client._connection._view_store.dispatch_view(2,i.data["custom_id"],i)
            await asyncio.sleep(.03)
            i.response.defer.assert_not_awaited()
        asyncio.run(check())
