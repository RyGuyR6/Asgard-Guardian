"""Fetch fresh channel inventory without discarding unknown Discord channel types."""
import discord
from discord.abc import GuildChannel
from discord.channel import _guild_channel_factory

class UnknownChannel:
    def __init__(self, data):
        self.raw = data
        self.id = int(data["id"])
        self.name = data["name"]
        self.category_id = int(data["parent_id"]) if data.get("parent_id") else None

async def fetch_channels(guild):
    try:
        return await guild.fetch_channels()
    except discord.InvalidData:
        # Use the same REST endpoint, not the potentially incomplete gateway cache.
        rows = await guild._state.http.get_all_guild_channels(guild.id)
        result = []
        for row in rows:
            factory, _ = _guild_channel_factory(row["type"])
            if factory is None:
                result.append(UnknownChannel(row))
            else:
                result.append(factory(guild=guild, state=guild._state, data=row))
        return result

def channel_snapshot(c):
    if isinstance(c, UnknownChannel):
        d = c.raw
        return {"id": c.id, "name": c.name, "type": d["type"],
                "parent": c.category_id, "position": d.get("position"),
                "synced": None, "overwrites": [
                    {"id": int(o["id"]), "role": o["type"] == 0,
                     "allow": int(o["allow"]), "deny": int(o["deny"])}
                    for o in d.get("permission_overwrites", [])],
                "unsupported": True, "raw": d}
    return {"id": c.id, "name": c.name, "type": c.type.value,
            "parent": getattr(c, "category_id", None), "position": c.position,
            "synced": getattr(c, "permissions_synced", False),
            "overwrites": [{"id": t.id, "role": isinstance(t, discord.Role),
                            "allow": o.pair()[0].value, "deny": o.pair()[1].value}
                           for t, o in c.overwrites.items()]}
