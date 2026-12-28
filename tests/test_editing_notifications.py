"""Isolated workspace provisioning contract; no live Discord or network required."""
import asyncio
import importlib.util
import pathlib
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


class InvalidData(Exception):
    pass


class Overwrite:
    def __init__(self, **values):
        self.__dict__.update(values)


class Target:
    def __init__(self, ident, guild, bot=False):
        self.id, self.guild, self.bot = ident, guild, bot
        self.guild_permissions = types.SimpleNamespace(manage_channels=True, manage_webhooks=True)


class Role(Target):
    pass


class Channel:
    def __init__(self, guild, name, overwrites, category=None):
        self.guild, self.name, self.overwrites = guild, name, overwrites
        self.category_id = category.id if category else None
        self.id = 100 + len(guild.channels)
        self.hooks = []

    def overwrites_for(self, target):
        return self.overwrites.get(target, Overwrite(view_channel=None))

    async def webhooks(self):
        return self.hooks

    async def create_webhook(self, *, name, reason):
        hook = types.SimpleNamespace(id=99, name=name, user=self.guild.me)
        self.hooks.append(hook)
        return hook


class Category(Channel):
    pass


class Text(Channel):
    pass


class Guild:
    def __init__(self):
        self.id = 10
        self.default_role = Role(10, self)
        self.me = Target(20, self, bot=True)
        self.channels = []
        self.unknown_channel = False
        self.fallback_calls = 0
        self._state = types.SimpleNamespace(http=types.SimpleNamespace(get_all_guild_channels=self.raw_channels))

    async def fetch_channels(self):
        if self.unknown_channel:
            raise InvalidData("Unknown channel type 20")
        return self.channels

    async def raw_channels(self, guild_id):
        self.fallback_calls += 1
        assert guild_id == self.id
        return [{"id":"999","type":20,"name":"Existing unsupported channel","parent_id":None}] + [
            {"id":str(c.id),"type":4,"name":c.name,"parent_id":None} for c in self.channels if isinstance(c,Category)
        ]

    async def fetch_channel(self, ident):
        return next(c for c in self.channels if c.id == ident)

    async def create_category(self, name, *, overwrites, reason):
        c = Category(self, name, overwrites)
        self.channels.append(c)
        return c

    async def create_text_channel(self, name, *, category, overwrites, topic, reason):
        c = Text(self, name, overwrites, category)
        self.channels.append(c)
        return c


class WorkspaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        database = pathlib.Path(self.temp.name) / "guardian.db"
        discord = types.ModuleType("discord")
        discord.PermissionOverwrite, discord.Role = Overwrite, Role
        discord.CategoryChannel, discord.TextChannel = Category, Text
        discord.app_commands = types.SimpleNamespace()
        discord.InvalidData = InvalidData
        abc = types.ModuleType("discord.abc")
        abc.GuildChannel = Channel
        channel = types.ModuleType("discord.channel")
        channel._guild_channel_factory = lambda kind: (
            (lambda *, guild, state, data: next(c for c in guild.channels if c.id == int(data["id"]))) if kind==4 else None,
            kind
        )
        ext = types.ModuleType("discord.ext")
        ext.tasks = types.SimpleNamespace()
        archive = types.ModuleType("archive")
        archive.db = lambda: sqlite3.connect(database)
        source = pathlib.Path(__file__).resolve().parents[1] / "editing_notifications.py"
        spec = importlib.util.spec_from_file_location("editing_notifications_isolated", source)
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"discord":discord, "discord.ext":ext, "discord.abc":abc,
                                      "discord.channel":channel,"archive":archive}):
            compat = importlib.util.spec_from_file_location("channel_compat", source.parent / "channel_compat.py")
            module = importlib.util.module_from_spec(compat)
            sys.modules["channel_compat"] = module
            compat.loader.exec_module(module)
            spec.loader.exec_module(self.module)
        self.guild = Guild()
        self.editor = Target(30,self.guild)
        self.creator = Target(40,self.guild)

    async def test_private_permissions_and_repeat_setup(self):
        alerts, chat = await self.module.provision(self.guild, self.editor, self.creator)
        self.assertEqual(len(self.guild.channels), 3)
        self.assertFalse(alerts.overwrites[self.guild.default_role].view_channel)
        self.assertFalse(alerts.overwrites[self.editor].send_messages)
        self.assertTrue(chat.overwrites[self.creator].send_messages)
        self.assertEqual(set(alerts.overwrites), {self.guild.default_role,self.guild.me,self.editor,self.creator})
        self.assertEqual(len(alerts.hooks),1)
        self.assertEqual(await self.module.provision(self.guild,self.editor,self.creator),(alerts,chat))
        self.assertEqual(len(self.guild.channels),3)
        self.assertEqual(len(alerts.hooks),1)

    async def test_permissions_change_detected(self):
        alerts,_=await self.module.provision(self.guild,self.editor,self.creator)
        alerts.overwrites[Role(88,self.guild)]=Overwrite(view_channel=True)
        with self.assertRaisesRegex(ValueError, "permissions changed"):
            await self.module.provision(self.guild,self.editor,self.creator)

    async def test_wrong_member_and_conflict_rejected(self):
        await self.module.provision(self.guild,self.editor,self.creator)
        with self.assertRaisesRegex(ValueError,"different"):
            await self.module.provision(self.guild,self.editor,Target(41,self.guild))
        with self.assertRaisesRegex(ValueError,"distinct"):
            await self.module.provision(self.guild,self.editor,self.editor)
        self.assertEqual(len(self.guild.channels),3)

    async def test_unregistered_existing_category_untouched(self):
        await self.guild.create_category(self.module.CATEGORY,overwrites={},reason="test")
        with self.assertRaisesRegex(ValueError,"already exists"):
            await self.module.provision(self.guild,self.editor,self.creator)
        self.assertEqual(len(self.guild.channels),1)


    async def test_asgard_unknown_channel_type_does_not_break_setup(self):
        self.guild.unknown_channel=True
        alerts,chat=await self.module.provision(self.guild,self.editor,self.creator)
        self.assertEqual(self.guild.fallback_calls,1)
        self.assertEqual(len(self.guild.channels),3)
        self.assertTrue(self.module.is_private(alerts,self.guild,self.module.stored(self.guild.id),self.guild.me.id))
        self.assertEqual(await self.module.provision(self.guild,self.editor,self.creator),(alerts,chat))
        self.assertEqual(self.guild.fallback_calls,1)

    async def test_unknown_channel_fallback_preserves_category_collision_check(self):
        self.guild.unknown_channel=True
        await self.guild.create_category(self.module.CATEGORY,overwrites={},reason="test")
        with self.assertRaisesRegex(ValueError,"already exists"):
            await self.module.provision(self.guild,self.editor,self.creator)
        self.assertEqual(self.guild.fallback_calls,1)
        self.assertEqual(len(self.guild.channels),1)
