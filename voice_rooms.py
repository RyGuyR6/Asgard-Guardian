"""Opt-in persistent temporary voice rooms."""
import asyncio
import logging
from contextlib import closing
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from layout import canonical

LONGHOUSE = "🔱・THE LONGHOUSE | VOICE"

def store(sql, args=()):
    with closing(db()) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS voice_config (guild TEXT PRIMARY KEY, lobby TEXT NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS voice_rooms (guild TEXT, channel TEXT PRIMARY KEY, owner TEXT NOT NULL, category TEXT NOT NULL)")
        return con.execute(sql,args).fetchall()

def register(client, tree, guild, owner_only):
    group = app_commands.Group(name="room",description="Longhouse temporary voice rooms")
    lock = asyncio.Lock()
    gid = str(guild.id)

    def rooms():
        return store("SELECT channel,owner,category FROM voice_rooms WHERE guild=?",(gid,))

    def lobby_id():
        rows = store("SELECT lobby FROM voice_config WHERE guild=?",(gid,))
        return int(rows[0][0]) if rows else None

    @group.command(name="configure",description="Enable a dedicated Join to Create voice channel")
    async def configure(i:discord.Interaction, lobby:discord.VoiceChannel, confirm:bool):
        if not await owner_only(i): return
        if not confirm or not lobby.category or canonical(lobby.category.name)!=LONGHOUSE or lobby.name.casefold()!="join to create":
            return await i.response.send_message("Create a voice channel named Join to Create in The Longhouse, then confirm.",ephemeral=True)
        if any(int(row[0])==lobby.id for row in rooms()):
            return await i.response.send_message("A temporary room cannot be the lobby.",ephemeral=True)
        async with lock:
            store("INSERT OR REPLACE INTO voice_config VALUES (?,?)",(gid,str(lobby.id)))
        await i.response.send_message("Join to Create enabled.",ephemeral=True)

    @group.command(name="disable",description="Disable new temporary rooms")
    async def disable(i:discord.Interaction, confirm:bool):
        if not await owner_only(i): return
        if not confirm: return await i.response.send_message("Confirmation required.",ephemeral=True)
        async with lock:
            store("DELETE FROM voice_config WHERE guild=?",(gid,))
        await i.response.send_message("Creation disabled. Existing temporary rooms still clean up when empty.",ephemeral=True)

    async def cleanup(g):
        for cid,owner,category in rooms():
            c=g.get_channel(int(cid))
            if c is None:
                try: c=await g.fetch_channel(int(cid))
                except discord.NotFound:
                    store("DELETE FROM voice_rooms WHERE guild=? AND channel=?",(gid,cid))
                    continue
                except discord.HTTPException: continue
            if not isinstance(c,discord.VoiceChannel) or c.category_id!=int(category) or not c.category or canonical(c.category.name)!=LONGHOUSE or c.id==lobby_id():
                continue
            if not c.members:
                try: await c.delete(reason="Guardian empty temporary room")
                except discord.NotFound: pass
                except discord.HTTPException: continue
                store("DELETE FROM voice_rooms WHERE guild=? AND channel=?",(gid,cid))

    @tasks.loop(seconds=60)
    async def sweep():
        g=client.get_guild(guild.id)
        if not g or g.unavailable: return
        async with lock:
            try: await cleanup(g)
            except Exception: logging.exception("Temporary room cleanup failed")

    @sweep.before_loop
    async def ready():
        await client.wait_until_ready()

    async def voice(member,before,after):
        if member.bot or member.guild.id!=guild.id or before.channel==after.channel: return
        async with lock:
            lobby=after.channel
            if not lobby or lobby.id!=lobby_id() or not isinstance(lobby,discord.VoiceChannel): return
            if not lobby.category or canonical(lobby.category.name)!=LONGHOUSE: return
            if not member.voice or member.voice.channel!=lobby: return
            existing=next((member.guild.get_channel(int(cid)) for cid,owner,cat in rooms() if owner==str(member.id)),None)
            if existing and isinstance(existing,discord.VoiceChannel) and existing.category_id==lobby.category_id:
                try: await member.move_to(existing,reason="Guardian existing room")
                except discord.HTTPException: pass
                return
            if len(rooms())>=25: return
            # Copy lobby restrictions rather than granting new access.
            try:
                c=await member.guild.create_voice_channel(
                    name=f"{member.display_name[:70]} • Room",category=lobby.category,
                    overwrites=lobby.overwrites,reason="Guardian temporary room")
                store("INSERT INTO voice_rooms VALUES (?,?,?,?)",(gid,str(c.id),str(member.id),str(lobby.category_id)))
                if member.voice and member.voice.channel==lobby:
                    await member.move_to(c,reason="Guardian temporary room")
            except Exception: logging.exception("Temporary room creation or move failed")

    async def owned(i):
        if i.guild_id!=guild.id or not isinstance(i.user,discord.Member) or not i.user.voice:
            return None
        c=i.user.voice.channel
        if not isinstance(c,discord.VoiceChannel) or not c.category or canonical(c.category.name)!=LONGHOUSE or c.id==lobby_id(): return None
        return c if any(cid==str(c.id) and owner==str(i.user.id) and cat==str(c.category_id) for cid,owner,cat in rooms()) else None

    @group.command(name="rename",description="Rename your temporary room")
    async def rename(i:discord.Interaction,name:app_commands.Range[str,1,80]):
        await i.response.defer(ephemeral=True)
        async with lock:
            c=await owned(i)
            if not c: return await i.followup.send("Join your own temporary room first.",ephemeral=True)
            await c.edit(name=name,reason="Guardian room owner rename")
        await i.followup.send("Room renamed.",ephemeral=True)

    @group.command(name="limit",description="Set your room capacity; zero means unlimited")
    async def limit(i:discord.Interaction,players:app_commands.Range[int,0,99]):
        await i.response.defer(ephemeral=True)
        async with lock:
            c=await owned(i)
            if not c: return await i.followup.send("Join your own temporary room first.",ephemeral=True)
            await c.edit(user_limit=players,reason="Guardian room owner capacity")
        await i.followup.send("Room capacity updated.",ephemeral=True)

    tree.add_command(group,guild=guild)
    return sweep,voice
