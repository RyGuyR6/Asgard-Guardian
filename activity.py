"""Opt-in, timestamp-only member activity tracking."""
import time
import asyncio
import logging
from datetime import time as clock
from zoneinfo import ZoneInfo
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from members import private_log
from layout import THEME, canonical

def settings(guild,channel=None):
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS activity_config (guild TEXT PRIMARY KEY, channel TEXT, started INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS activity_seen (guild TEXT, member TEXT, kind TEXT, stamp INTEGER, PRIMARY KEY(guild,member,kind))")
        c.execute("CREATE TABLE IF NOT EXISTS activity_exempt (guild TEXT, member TEXT, PRIMARY KEY(guild,member))")
        if channel is not None:
            c.execute("INSERT INTO activity_config VALUES (?,?,?) ON CONFLICT(guild) DO UPDATE SET channel=excluded.channel,started=CASE WHEN activity_config.channel='0' THEN excluded.started ELSE activity_config.started END",(str(guild),str(channel),int(time.time())))
            if not channel:
                c.execute("DELETE FROM activity_seen WHERE guild=?",(str(guild),))
        row=c.execute("SELECT channel,started FROM activity_config WHERE guild=?",(str(guild),)).fetchone()
    return (int(row[0]),row[1]) if row else (0,0)

def record(guild,member,kind,stamp=None):
    if not settings(guild)[0]:return
    with db() as c:
        c.execute("INSERT INTO activity_seen VALUES (?,?,?,?) ON CONFLICT(guild,member,kind) DO UPDATE SET stamp=max(stamp,excluded.stamp)",(str(guild),str(member),kind,int(time.time() if stamp is None else stamp)))

def rows(guild):
    settings(guild)
    with db() as c:
        seen={}
        for member,kind,stamp in c.execute("SELECT member,kind,stamp FROM activity_seen WHERE guild=?",(str(guild),)):
            seen.setdefault(int(member),{})[kind]=stamp
        exempt={int(r[0]) for r in c.execute("SELECT member FROM activity_exempt WHERE guild=?",(str(guild),))}
    return seen,exempt

def report(members,seen,exempt,started,now):
    result=[]
    for m in members:
        if m.bot or m.id in exempt:continue
        baseline=max(started,int(m.joined_at.timestamp()) if m.joined_at else started)
        data=seen.get(m.id,{})
        server=max([baseline]+[data.get(k,0) for k in ("message","voice","command")])
        presence=max(baseline,data.get("presence",0))
        result.append((m.id,max(0,(now-server)//86400),max(0,(now-presence)//86400)))
    return sorted(result,key=lambda x:(-x[1],-x[2],x[0]))

def format_report(result):
    lines=["Observed inactivity (not actual Discord login history).","Server / visible presence: "+ " | ".join(f"{d}d+: {sum(s>=d for _,s,p in result)}/{sum(p>=d for _,s,p in result)}" for d in (7,14,30))]
    inactive=[(m,s,p) for m,s,p in result if max(s,p)>=7]
    lines.extend(f"<@{m}> — server {s}d / presence {p}d" for m,s,p in inactive[:25])
    if len(inactive)>25:lines.append(f"Showing 25 of {len(inactive)} members.")
    return "\n".join(lines)

def register(client,tree,guild,owner_only,lock):
    group=app_commands.Group(name="activity",description="Owner-only inactivity reports")
    def observe(member,kind):
        if member.guild.id==guild.id and not member.bot:
            record(guild.id,member.id,kind)
    async def on_message(message):
        if message.guild and message.guild.id==guild.id and not message.author.bot:
            record(guild.id,message.author.id,"message")
    async def on_voice_state_update(member,before,after):
        if before.channel!=after.channel:observe(member,"voice")
    async def on_presence_update(before,after):
        if after.status!=discord.Status.offline:observe(after,"presence")
    async def on_interaction(i):
        logging.info('Interaction received: guild=%s type=%s', i.guild_id, i.type)
        if i.guild_id==guild.id and not i.user.bot and i.type==discord.InteractionType.application_command:
            try:
                await asyncio.to_thread(record,guild.id,i.user.id,"command")
            except Exception:
                logging.exception("Activity command timestamp failed")
    # Client event handlers do not replace CommandTree's internal interaction dispatch.
    client.event(on_message)
    client.event(on_voice_state_update)
    client.event(on_presence_update)
    client.event(on_interaction)
    @group.command(name="configure",description="Enable private reports; omit channel to disable and clear timestamps")
    async def configure(i:discord.Interaction,confirm:bool,channel:discord.TextChannel=None):
        if not await owner_only(i):return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            if channel:
                dest=await i.guild.fetch_channel(channel.id)
                if not isinstance(dest,discord.TextChannel) or canonical(dest.name)!="inactive-members" or not private_log(dest):
                    await i.followup.send("Select the restricted inactive-members channel.",ephemeral=True)
                    return
            settings(i.guild_id,channel.id if channel else 0)
        await i.followup.send("Activity configuration saved.",ephemeral=True)
    @group.command(name="exempt",description="Set member exemption from reports")
    async def exempt(i:discord.Interaction,member:discord.Member,enabled:bool,confirm:bool):
        if not await owner_only(i):return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        settings(i.guild_id)
        with db() as c:
            if enabled:c.execute("INSERT OR IGNORE INTO activity_exempt VALUES (?,?)",(str(i.guild_id),str(member.id)))
            else:c.execute("DELETE FROM activity_exempt WHERE guild=? AND member=?",(str(i.guild_id),str(member.id)))
        await i.response.send_message("Exemption updated.",ephemeral=True)
    @group.command(name="check",description="Show observed timestamps for a member")
    async def check(i:discord.Interaction,member:discord.Member):
        if not await owner_only(i):return
        channel,started=settings(i.guild_id)
        seen,exempt=rows(i.guild_id)
        data=seen.get(member.id,{})
        msg="Tracking disabled." if not channel else "\n".join(f"{k}: "+(f"<t:{data[k]}:R>" if k in data else "Not observed") for k in ("presence","message","voice","command"))
        await i.response.send_message(msg,ephemeral=True)
    async def collect(g):
        channel,started=settings(g.id)
        if not channel:return None
        if not g.chunked:await g.chunk(cache=True)
        for m in g.members:
            if m.bot:continue
            if m.status!=discord.Status.offline:observe(m,"presence")
            if m.voice and m.voice.channel:observe(m,"voice")
        seen,exempt=rows(g.id)
        return channel,format_report(report(g.members,seen,exempt,started,int(time.time())))
    @group.command(name="inactive",description="Show current inactivity report")
    async def inactive(i:discord.Interaction):
        if not await owner_only(i):return
        await i.response.defer(ephemeral=True)
        result=await collect(i.guild)
        await i.followup.send(result[1] if result else "Tracking disabled.",ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
    @tasks.loop(time=clock(hour=10,tzinfo=ZoneInfo("America/Chicago")))
    async def poll():
        try:
            g=client.get_guild(guild.id)
            if not g:return
            result=await collect(g)
            if not result:return
            channel,msg=result
            async with lock:
                if settings(g.id)[0]!=channel:return
                dest=await g.fetch_channel(channel)
                if isinstance(dest,discord.TextChannel) and canonical(dest.name)=="inactive-members" and private_log(dest):
                    await dest.send(embed=discord.Embed(title="Heimdall | Inactivity report",description=msg,color=THEME),allowed_mentions=discord.AllowedMentions.none())
        except Exception:logging.exception("Activity report failed")
    @poll.before_loop
    async def ready():await client.wait_until_ready()
    tree.add_command(group,guild=guild)
    return poll
