"""Opt-in aggregate weekly community reports, no message content."""
import logging
from contextlib import closing
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from members import private_log
from layout import THEME, canonical, STAFF

ZONE=ZoneInfo("America/Chicago")

def query(sql,args=()):
    with closing(db()) as c,c:
        c.execute("CREATE TABLE IF NOT EXISTS analytics_config (guild TEXT PRIMARY KEY, channel TEXT, started TEXT, sent TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS analytics_daily (guild TEXT, day TEXT, kind TEXT, count INTEGER, PRIMARY KEY(guild,day,kind))")
        return c.execute(sql,args).fetchall()

def register(client,tree,guild,owner_only):
    import asyncio
    lock=asyncio.Lock()
    gid=str(guild.id)
    group=app_commands.Group(name="analytics",description="Private weekly community analytics")
    def config():
        rows=query("SELECT channel,started,sent FROM analytics_config WHERE guild=?",(gid,))
        return rows[0] if rows else None
    def count(kind):
        day=datetime.now(ZONE).date().isoformat()
        query("INSERT INTO analytics_daily (guild,day,kind,count) SELECT ?,?,?,1 WHERE EXISTS (SELECT 1 FROM analytics_config WHERE guild=?) ON CONFLICT(guild,day,kind) DO UPDATE SET count=count+1",(gid,day,kind,gid))
    async def observe(member,kind):
        if member.guild.id==guild.id and not member.bot:
            try: count(kind)
            except Exception: logging.exception("Analytics counter failed")
    async def join(member): await observe(member,"joins")
    async def leave(member): await observe(member,"leaves")
    async def voice(member,before,after):
        if before.channel!=after.channel and after.channel: await observe(member,"voice joins")
    async def message(m):
        if m.guild and m.guild.id==guild.id and not m.author.bot:
            try: count("messages")
            except Exception: logging.exception("Analytics counter failed")
    def safe(c):
        return isinstance(c,discord.TextChannel) and c.category and canonical(c.category.name)==STAFF[0] and private_log(c)
    async def build(g,start,end):
        totals=dict(query("SELECT kind,SUM(count) FROM analytics_daily WHERE guild=? AND day>=? AND day<? GROUP BY kind",(gid,start,end)))
        if not g.chunked: await g.chunk(cache=True)
        humans=sum(not m.bot for m in g.members)
        e=discord.Embed(title="Asgard Guardian | Community analytics",color=THEME,description=f"{start} through {end} (end exclusive, Central time)")
        e.add_field(name="Current human members",value=str(humans))
        for label,key in (("Joins","joins"),("Departures","leaves"),("Messages observed","messages"),("Voice joins / moves","voice joins")):
            e.add_field(name=label,value=str(totals.get(key,0)))
        e.add_field(name="Net membership change",value=str(totals.get("joins",0)-totals.get("leaves",0)))
        e.set_footer(text="Counts since opt-in while Guardian is online; voice events are not unique users or duration.")
        return e
    @group.command(name="configure",description="Enable private weekly reports")
    async def configure(i:discord.Interaction,channel:discord.TextChannel,confirm:bool):
        if not await owner_only(i): return
        if not confirm or not safe(channel): return await i.response.send_message("Confirm an administrator-only staff text channel.",ephemeral=True)
        async with lock:
            query("INSERT INTO analytics_config VALUES (?,?,?,NULL) ON CONFLICT(guild) DO UPDATE SET channel=excluded.channel",(gid,str(channel.id),datetime.now(ZONE).date().isoformat()))
        await i.response.send_message("Weekly reports enabled for Mondays at 10 AM Central.",ephemeral=True)
    @group.command(name="preview",description="Preview observed activity for the last seven days")
    async def preview(i:discord.Interaction):
        if not await owner_only(i): return
        if not config(): return await i.response.send_message("Analytics disabled.",ephemeral=True)
        await i.response.defer(ephemeral=True)
        today=datetime.now(ZONE).date()
        await i.followup.send(embed=await build(i.guild,max(config()[1],(today-timedelta(days=6)).isoformat()),(today+timedelta(days=1)).isoformat()),ephemeral=True)
    @group.command(name="disable",description="Disable analytics and clear aggregate counters")
    async def disable(i:discord.Interaction,confirm:bool):
        if not await owner_only(i): return
        if not confirm: return await i.response.send_message("Confirmation required.",ephemeral=True)
        async with lock:
            query("DELETE FROM analytics_config WHERE guild=?",(gid,))
            query("DELETE FROM analytics_daily WHERE guild=?",(gid,))
        await i.response.send_message("Analytics disabled and counters cleared.",ephemeral=True)
    @tasks.loop(minutes=15)
    async def poll():
        try:
            async with lock:
                cfg=config()
                now=datetime.now(ZONE)
                monday=now.date()-timedelta(days=now.weekday())
                end=monday.isoformat()
                if not cfg or now.weekday()!=0 or now.hour<10 or cfg[2]==end or cfg[1]>=end:return
                g=client.get_guild(guild.id)
                if not g or g.unavailable:return
                c=await g.fetch_channel(int(cfg[0]))
                if not safe(c):return
                await c.send(embed=await build(g,max(cfg[1],(monday-timedelta(days=7)).isoformat()),end),allowed_mentions=discord.AllowedMentions.none())
                query("UPDATE analytics_config SET sent=? WHERE guild=?",(end,gid))
                query("DELETE FROM analytics_daily WHERE guild=? AND day<?",(gid,(monday-timedelta(days=90)).isoformat()))
        except Exception:logging.exception("Analytics report failed")
    @poll.before_loop
    async def ready():await client.wait_until_ready()
    tree.add_command(group,guild=guild)
    return poll,join,leave,voice,message
