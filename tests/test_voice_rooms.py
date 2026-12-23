import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from voice_rooms import create_temporary_room


class TemporaryRoomBitrateTests(unittest.IsolatedAsyncioTestCase):
    async def test_uses_current_server_limit_and_preserves_permissions(self):
        created = object()
        guild = SimpleNamespace(
            bitrate_limit=96000.0,
            create_voice_channel=AsyncMock(return_value=created),
        )
        member = SimpleNamespace(guild=guild, display_name="Player")
        lobby = SimpleNamespace(category=object(), overwrites={"role": "overwrite"})
        for limit in (96000.0, 128000.0, 256000.0, 384000.0):
            guild.bitrate_limit = limit
            guild.create_voice_channel.reset_mock()
            self.assertIs(await create_temporary_room(member, lobby), created)
            guild.create_voice_channel.assert_awaited_once_with(
                name="Player • Room",
                category=lobby.category,
                overwrites=lobby.overwrites,
                bitrate=int(limit),
                reason="Guardian temporary room",
            )
            self.assertIsInstance(guild.create_voice_channel.call_args.kwargs["bitrate"], int)
