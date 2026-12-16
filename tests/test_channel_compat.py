import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock
import discord
from channel_compat import fetch_channels, channel_snapshot
from archive import selected

class ChannelCompatibilityTests(unittest.TestCase):
    def test_unknown_channel_preserved(self):
        raw = {"id":"123", "name":"new-channel", "type":20, "position":4,
               "parent_id":"456", "permission_overwrites":[
                   {"id":"789","type":0,"allow":"0","deny":"1024"}]}
        guild = SimpleNamespace(id=1, fetch_channels=AsyncMock(side_effect=discord.InvalidData("unknown")),
            _state=SimpleNamespace(http=SimpleNamespace(get_all_guild_channels=AsyncMock(return_value=[raw]))))
        channels = asyncio.run(fetch_channels(guild))
        row = channel_snapshot(channels[0])
        self.assertEqual(row["raw"], raw)
        self.assertEqual(row["overwrites"][0]["deny"], 1024)
        self.assertEqual(row["parent"], 456)
        with self.assertRaises(ValueError):
            selected({"channels":[row]}, "123")
