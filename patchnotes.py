"""Opt-in official publisher patch article link announcements."""
import re
import os
from datetime import time, datetime, timezone
from zoneinfo import ZoneInfo
import logging
from html.parser import HTMLParser
from urllib.parse import urljoin,urlsplit
import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from layout import THEME

SOURCES={
"league":("https://www.leagueoflegends.com/en-us/news/tags/patch-notes/",r"/en-us/news/game-updates/patch-[^/]+-notes/?$"),
"siege":("https://www.ubisoft.com/en-us/game/rainbow-six/siege",r"/en-us/game/rainbow-six/siege/news-updates/[^/]+/[^/]*patch-notes[^/]*$"),
"madden":("https://www.ea.com/games/madden-nfl/madden-nfl-27/news",r"/games/madden-nfl/(?:madden-nfl-27/)?news/[^/]*(?:title-update|m27-title-update)[^/]*$")
}
GAMES={"league":("League of Legends","⚔️","Riot Games"),"siege":("Rainbow Six Siege","🛡️","Ubisoft"),"madden":("Madden NFL 27","🏈","EA Sports")}

def patch_embed(game,link,preview=False,avatar=None):
    name,icon,publisher=GAMES[game]
    e=discord.Embed(title=icon+"  "+name+" | Patch notes",url=link,color=THEME,
        description=("**PREVIEW — not a new release**\n" if preview else "**New official update detected**\n")+"Read the publisher's full notes for changes, fixes and balance updates.",timestamp=datetime.now(timezone.utc))
    e.set_author(name="MIMIR • ASGARD GUARDIAN",icon_url=avatar)
    art=os.getenv("PATCH_ART_"+game.upper(),"").strip()
    if art.startswith("https://"):e.set_image(url=art)
    e.add_field(name="Publisher",value=publisher)
    e.add_field(name="Source",value="Official publisher website")
    e.set_footer(text="Asgard Guardian • "+("Preview" if preview else "Detected at"))
    return e

def patch_view(link,preview=False):
    view=discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="Official news" if preview else "Read patch notes",url=link,emoji="📜"))
    return view

class Links(HTMLParser):
    def __init__(self,game):
        super().__init__()
        self.base,self.pattern=SOURCES[game]
        self.urls=[]
    def handle_starttag(self,tag,attrs):
        if tag!="a": return
        href=dict(attrs).get("href")
        if not href:return
        u=urlsplit(urljoin(self.base,href))
        if u.scheme=="https" and u.netloc==urlsplit(self.base).netloc and re.fullmatch(self.pattern,u.path,re.I):
            link=u._replace(query="",fragment="").geturl()
            if link not in self.urls:self.urls.append(link)

def store(guild,game,channel=None):
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS patch_config (guild TEXT, game TEXT, channel TEXT, PRIMARY KEY(guild,game))")
        c.execute("CREATE TABLE IF NOT EXISTS patch_seen (guild TEXT, game TEXT, url TEXT, PRIMARY KEY(guild,game,url))")
        if channel is not None:
            c.execute("INSERT OR REPLACE INTO patch_config VALUES (?,?,?)",(str(guild),game,str(channel)))
            c.execute("DELETE FROM patch_seen WHERE guild=? AND game=?",(str(guild),game))
        row=c.execute("SELECT channel FROM patch_config WHERE guild=? AND game=?",(str(guild),game)).fetchone()
        seen={r[0] for r in c.execute("SELECT url FROM patch_seen WHERE guild=? AND game=?",(str(guild),game))}
    return int(row[0]) if row else 0,seen

def mark(guild,game,urls):
    with db() as c:
        c.executemany("INSERT OR IGNORE INTO patch_seen VALUES (?,?,?)",[(str(guild),game,u) for u in urls])

def register(client,tree,guild,owner_only,lock):
    group=app_commands.Group(name="patchnotes",description="Official game patch announcements")
    @group.command(name="configure",description="Select game and destination; omit channel to disable")
    @app_commands.choices(game=[app_commands.Choice(name=x,value=x) for x in SOURCES])
    async def configure(i:discord.Interaction,game:str,confirm:bool,channel:discord.TextChannel=None):
        if not await owner_only(i):return
        if not confirm or game not in SOURCES:
            await i.response.send_message("Valid game and confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            store(i.guild_id,game,channel.id if channel else 0)
        await i.followup.send("Saved. First successful check establishes a baseline.",ephemeral=True)
    @group.command(name="status", description="Show configured destinations and feed baselines")
    async def status(i: discord.Interaction):
        if not await owner_only(i):
            return
        await i.response.defer(ephemeral=True)
        lines = ["Patch-note channels (read-only; this does not reset baselines):"]
        for game, (name, _, _) in GAMES.items():
            channel_id, seen = store(i.guild_id, game)
            if not channel_id:
                lines.append(f"{name}: Disabled")
                continue
            try:
                dest = await i.guild.fetch_channel(channel_id)
                if not isinstance(dest, discord.TextChannel):
                    lines.append(f"{name}: configured destination is not a text channel (ID {channel_id})")
                    continue
                baseline = f"Baseline ready ({len(seen)} article links recorded)" if seen else "Waiting for the first successful feed check"
                lines.append(f"{name}: {dest.mention} — {baseline}")
            except discord.NotFound:
                lines.append(f"{name}: destination missing (ID {channel_id})")
            except discord.HTTPException:
                lines.append(f"{name}: destination could not be checked (ID {channel_id})")
        await i.followup.send("\n".join(lines), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @group.command(name="preview",description="Privately preview a patch announcement")
    @app_commands.choices(game=[app_commands.Choice(name=x,value=x) for x in SOURCES])
    async def preview(i:discord.Interaction,game:str):
        if not await owner_only(i):return
        if game not in SOURCES:return
        await i.response.send_message(embed=patch_embed(game,SOURCES[game][0],True,client.user.display_avatar.url),view=patch_view(SOURCES[game][0],True),ephemeral=True)
    @tasks.loop(time=time(hour=10, tzinfo=ZoneInfo("America/Chicago")))
    async def poll():
        g=client.get_guild(guild.id)
        if not g:return
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
            for game,(url,_) in SOURCES.items():
                try:
                    channel,seen=store(g.id,game)
                    if not channel:continue
                    async with session.get(url,allow_redirects=False) as response:
                        response.raise_for_status()
                        if response.status!=200:continue
                        data=bytearray()
                        async for chunk in response.content.iter_chunked(65536):
                            data.extend(chunk)
                            if len(data)>5000000:raise ValueError("Page too large")
                    parser=Links(game)
                    parser.feed(data.decode("utf-8",errors="replace"))
                    if not parser.urls:raise ValueError("No matching patch links")
                    async with lock:
                        if store(g.id,game)!=(channel,seen):continue
                        if not seen:
                            mark(g.id,game,parser.urls)
                            continue
                        dest=await g.fetch_channel(channel)
                        if not isinstance(dest,discord.TextChannel):continue
                        for link in reversed(parser.urls):
                            if link in seen:continue
                            await dest.send(embed=patch_embed(game,link,avatar=client.user.display_avatar.url),view=patch_view(link),allowed_mentions=discord.AllowedMentions.none())
                            mark(g.id,game,[link])
                except Exception:
                    logging.exception("Patch check failed: %s",game)
    @poll.before_loop
    async def ready():await client.wait_until_ready()
    tree.add_command(group,guild=guild)
    return poll
