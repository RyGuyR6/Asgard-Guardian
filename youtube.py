"""YouTube public feed announcements with persistent baseline."""
import re
import logging
import xml.etree.ElementTree as ET
import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from layout import THEME

log=logging.getLogger(__name__)
NS={"a":"http://www.w3.org/2005/Atom","yt":"http://www.youtube.com/xml/schemas/2015"}

def channel_id(value):
    value=value.strip()
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}",value):
        raise ValueError("Enter the YouTube channel ID beginning with UC.")
    return value

def watches(guild, source=None, dest=None, remove=False):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS youtube_watch (guild TEXT, source TEXT, dest TEXT, initialized INTEGER DEFAULT 0, PRIMARY KEY(guild,source))")
        con.execute("CREATE TABLE IF NOT EXISTS youtube_seen (guild TEXT, source TEXT, video TEXT, PRIMARY KEY(guild,source,video))")
        if source and remove:
            con.execute("DELETE FROM youtube_watch WHERE guild=? AND source=?",(str(guild),source))
            con.execute("DELETE FROM youtube_seen WHERE guild=? AND source=?",(str(guild),source))
        elif source and dest:
            con.execute("INSERT INTO youtube_watch(guild,source,dest) VALUES (?,?,?) ON CONFLICT(guild,source) DO UPDATE SET dest=excluded.dest",(str(guild),source,str(dest)))
        return con.execute("SELECT source,dest,initialized FROM youtube_watch WHERE guild=? ORDER BY source",(str(guild),)).fetchall()

def seen(guild,source,ids=(),baseline=False):
    with db() as con:
        con.executemany("INSERT OR IGNORE INTO youtube_seen VALUES (?,?,?)",[(str(guild),source,v) for v in ids])
        if baseline:
            con.execute("UPDATE youtube_watch SET initialized=1 WHERE guild=? AND source=?",(str(guild),source))
        return {r[0] for r in con.execute("SELECT video FROM youtube_seen WHERE guild=? AND source=?",(str(guild),source))}

def parse_feed(data):
    root=ET.fromstring(data)
    if root.tag!="{http://www.w3.org/2005/Atom}feed":
        raise ValueError("Invalid feed")
    result=[]
    for entry in root.findall("a:entry",NS):
        video=entry.findtext("yt:videoId",namespaces=NS)
        if video and re.fullmatch(r"[A-Za-z0-9_-]{11}",video):
            result.append((video,entry.findtext("a:title",default="New upload",namespaces=NS)))
    return result

def upload_embed(source,creator,video=None,title="No uploads available",test=False):
    url="https://www.youtube.com/watch?v="+video if video else "https://www.youtube.com/channel/"+source
    e=discord.Embed(title=("TEST • " if test else "")+"🔴 New YouTube upload!",description=f"**{discord.utils.escape_markdown(creator[:200])}**\n{title[:1000]}\n\n[▶ Watch on YouTube]({url})"+("\n\nTest only — not a new upload." if test else ""),url=url,color=THEME)
    e.set_author(name="ᛒ BIFROST | CREATOR SPOTLIGHT")
    if video: e.set_image(url="https://i.ytimg.com/vi/"+video+"/hqdefault.jpg")
    e.set_footer(text="ASGARD • Supporting Our Creators")
    return e

def creator_name(data):
    return ET.fromstring(data).findtext("a:author/a:name",default="YouTube creator",namespaces=NS) or "YouTube creator"

def register(client,tree,guild,owner_only):
    group=app_commands.Group(name="youtube",description="Owner-managed upload announcements")

    @group.command(name="watch",description="Watch a YouTube channel ID")
    async def watch(i:discord.Interaction,source:str,channel:discord.TextChannel,confirm:bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        try:
            source=channel_id(source)
            rows=watches(i.guild_id)
            if len(rows)>=20 and source not in {r[0] for r in rows}:
                raise ValueError("Maximum 20 channels.")
            watches(i.guild_id,source,channel.id)
            await i.response.send_message("Watch saved. First successful feed check establishes baseline.",ephemeral=True)
        except ValueError as exc:
            await i.response.send_message(str(exc),ephemeral=True)

    @group.command(name="unwatch",description="Remove a YouTube watch")
    async def unwatch(i:discord.Interaction,source:str,confirm:bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        try:
            watches(i.guild_id,channel_id(source),remove=True)
            await i.response.send_message("Watch removed.",ephemeral=True)
        except ValueError as exc:
            await i.response.send_message(str(exc),ephemeral=True)

    @group.command(name="list",description="List watched YouTube channels")
    async def listing(i:discord.Interaction):
        if not await owner_only(i): return
        await i.response.send_message(("\n".join(f"{s}: <#{d}> | {'ready' if b else 'awaiting baseline'}" for s,d,b in watches(i.guild_id)) or "No watches.")[:1900],ephemeral=True)

    @group.command(name="testalert",description="Test a watched YouTube feed and destination")
    async def testalert(i:discord.Interaction,source:str):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        try:
            source=channel_id(source)
            row=next((r for r in watches(i.guild_id) if r[0]==source),None)
            if not row: raise ValueError("Register the channel first.")
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.get("https://www.youtube.com/feeds/videos.xml",params={"channel_id":source}) as response:
                    response.raise_for_status()
                    data=bytearray()
                    async for chunk in response.content.iter_chunked(65536):
                        data.extend(chunk)
                        if len(data)>1000000: raise ValueError("Feed too large.")
                    entries=parse_feed(bytes(data))
            if not any(r[:2]==row[:2] for r in watches(i.guild_id)): raise ValueError("Watch changed; retry.")
            dest=await i.guild.fetch_channel(int(row[1]))
            if not isinstance(dest,discord.TextChannel): raise ValueError("Invalid destination.")
            creator=creator_name(bytes(data))
            url="https://www.youtube.com/channel/"+source
            description="Bifrost upload test — not a new upload announcement."
            if entries:
                video,title=entries[0]
                url="https://www.youtube.com/watch?v="+video
                description+="\nSample upload: "+title[:3900]
            await dest.send(embed=upload_embed(source,creator,*(entries[0] if entries else (None,"No uploads available")),test=True),allowed_mentions=discord.AllowedMentions.none())
            await i.followup.send(f"Test delivered to {dest.mention}.",ephemeral=True)
        except ValueError as exc:
            await i.followup.send(str(exc),ephemeral=True)
        except (aiohttp.ClientError,TimeoutError,ET.ParseError,discord.HTTPException):
            await i.followup.send("Test failed: check feed access and channel permissions.",ephemeral=True)

    @tasks.loop(minutes=5)
    async def poll():
        g=client.get_guild(guild.id)
        if not g: return
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            for source,dest,baseline in watches(guild.id):
                try:
                    async with session.get("https://www.youtube.com/feeds/videos.xml",params={"channel_id":source}) as response:
                        response.raise_for_status()
                        data=bytearray()
                        async for chunk in response.content.iter_chunked(65536):
                            data.extend(chunk)
                            if len(data)>1000000: raise ValueError("Feed too large")
                        entries=parse_feed(data)
                        creator=creator_name(data)
                    if (source,dest,baseline) not in watches(guild.id): continue
                    if not baseline:
                        seen(guild.id,source,[v for v,_ in entries],True)
                        continue
                    known=seen(guild.id,source)
                    for video,title in reversed(entries):
                        if video in known: continue
                        if (source,dest,baseline) not in watches(guild.id): break
                        channel=await g.fetch_channel(int(dest))
                        if not isinstance(channel,discord.TextChannel): break
                        url="https://www.youtube.com/watch?v="+video
                        await channel.send(embed=upload_embed(source,creator,video,title),allowed_mentions=discord.AllowedMentions.none())
                        seen(guild.id,source,[video])
                except (aiohttp.ClientError,TimeoutError,ET.ParseError,ValueError,discord.HTTPException):
                    log.warning("YouTube check failed for %s",source)

    @poll.before_loop
    async def before():
        await client.wait_until_ready()
    tree.add_command(group,guild=guild)
    return poll
