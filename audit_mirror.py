"""Persistent, opt-in native Discord audit log mirror."""
import logging
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from members import private_log
from layout import THEME

log=logging.getLogger(__name__)

def state(guild, update=None):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS audit_mirror (guild TEXT PRIMARY KEY, channel TEXT NOT NULL, cursor TEXT NOT NULL)")
        if update is not None:
            con.execute("INSERT OR REPLACE INTO audit_mirror VALUES (?,?,?)",(str(guild),str(update[0]),str(update[1])))
        row=con.execute("SELECT channel,cursor FROM audit_mirror WHERE guild=?",(str(guild),)).fetchone()
    return tuple(map(int,row)) if row else (0,0)

def describe(value):
    if isinstance(value,discord.Permissions):
        return ", ".join(name for name,enabled in value if enabled) or "None"
    return str(value)

def render(entry):
    e=discord.Embed(title="Allfather's Audit Log | "+entry.action.name.replace("_"," ").title(),color=THEME,timestamp=entry.created_at)
    e.add_field(name="Performed by",value=(str(entry.user)+" ("+str(entry.user_id)+")")[:1024],inline=False)
    e.add_field(name="Target",value=(str(entry.target)+" ("+str(getattr(entry.target,"id","unknown"))+")")[:1024],inline=False)
    if entry.reason: e.add_field(name="Reason",value=entry.reason[:1024],inline=False)
    before=dict(entry.before)
    after=dict(entry.after)
    changes=[]
    for key in sorted(before.keys() | after.keys()):
        changes.append(f"{key}: {describe(before.get(key))} → {describe(after.get(key))}")
    if changes: e.add_field(name="Changes",value="\n".join(changes)[:1024],inline=False)
    e.set_footer(text=f"Asgard Guardian • Audit entry {entry.id}")
    return e

def register(client,tree,guild,owner_only,lock):
    group=app_commands.Group(name="auditlog",description="Native Discord audit mirror")

    @group.command(name="configure",description="Enable private audit mirror from now or disable")
    async def configure(i:discord.Interaction,confirm:bool,channel:discord.TextChannel=None):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required. Omit channel to disable.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            try:
                if channel is None:
                    state(i.guild_id,(0,0))
                else:
                    current=await i.guild.fetch_channel(channel.id)
                    if not isinstance(current,discord.TextChannel) or not private_log(current):
                        raise ValueError("Choose a restricted administrator-only log channel.")
                    cursor=discord.utils.time_snowflake(discord.utils.utcnow(),high=True)
                    state(i.guild_id,(current.id,cursor))
                await i.followup.send("Audit mirror configured. New entries only; prior history is not imported.",ephemeral=True)
            except (ValueError,discord.HTTPException) as exc:
                await i.followup.send(str(exc),ephemeral=True)

    @group.command(name="status",description="Show audit mirror destination and cursor")
    async def status(i:discord.Interaction):
        if not await owner_only(i): return
        channel,cursor=state(i.guild_id)
        await i.response.send_message(f"Destination: {channel or 'Disabled'}\nLast cursor: {cursor}\nWorker running: {poll.is_running()}",ephemeral=True)

    @tasks.loop(seconds=30)
    async def poll():
        try:
            async with lock:
                g=client.get_guild(guild.id)
                if g is None: return
                channel_id,cursor=state(g.id)
                if not channel_id: return
                channel=await g.fetch_channel(channel_id)
                if not isinstance(channel,discord.TextChannel) or not private_log(channel):
                    log.warning("Audit mirror paused: destination not private")
                    return
                async for entry in g.audit_logs(limit=50,after=discord.Object(id=cursor),oldest_first=True):
                    await channel.send(embed=render(entry),allowed_mentions=discord.AllowedMentions.none())
                    state(g.id,(channel_id,entry.id))
        except Exception:
            log.exception("Audit mirror cycle failed; retry next cycle")

    @poll.before_loop
    async def ready():
        await client.wait_until_ready()

    tree.add_command(group,guild=guild)
    return poll
