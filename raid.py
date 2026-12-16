"""Opt-in raid spike detection; alerts only, never automatic punishment."""
import time
import discord
from discord import app_commands
from archive import db
from members import private_log, send

def settings(guild, value=None):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS raid_settings (guild TEXT PRIMARY KEY, channel TEXT, threshold INTEGER, window INTEGER)")
        if value is not None:
            con.execute("INSERT OR REPLACE INTO raid_settings VALUES (?,?,?,?)",(str(guild),*value))
        return con.execute("SELECT channel,threshold,window FROM raid_settings WHERE guild=?",(str(guild),)).fetchone()

def record_join(guild, member, now, threshold, window):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS raid_joins (guild TEXT, member TEXT, stamp REAL, PRIMARY KEY(guild,member))")
        con.execute("CREATE TABLE IF NOT EXISTS raid_alerts (guild TEXT PRIMARY KEY, stamp REAL)")
        con.execute("DELETE FROM raid_joins WHERE stamp < ?",(now-3600,))
        con.execute("INSERT OR REPLACE INTO raid_joins VALUES (?,?,?)",(str(guild),str(member),now))
        count=con.execute("SELECT COUNT(*) FROM raid_joins WHERE guild=? AND stamp>=? AND stamp<=?",(str(guild),now-window,now)).fetchone()[0]
        last=con.execute("SELECT stamp FROM raid_alerts WHERE guild=?",(str(guild),)).fetchone()
        alert=count>=threshold and (last is None or now-last[0]>=window)
        if alert:
            con.execute("INSERT OR REPLACE INTO raid_alerts VALUES (?,?)",(str(guild),now))
        return count,alert

def register(tree,guild,owner_only):
    group=app_commands.Group(name="raid",description="Owner-only join spike monitoring")

    @group.command(name="configure",description="Configure private join spike alerts; omit channel to disable")
    async def configure(i:discord.Interaction, confirm:bool, channel:discord.TextChannel=None, threshold:app_commands.Range[int,3,100]=5, window_seconds:app_commands.Range[int,10,600]=60):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        if channel and not private_log(channel):
            await i.response.send_message("Select a restricted private log channel.",ephemeral=True)
            return
        settings(i.guild_id,(str(channel.id) if channel else None,threshold,window_seconds))
        await i.response.send_message("Raid alerts configured." if channel else "Raid alerts disabled.",ephemeral=True)

    @group.command(name="status",description="Show raid alert configuration")
    async def status(i:discord.Interaction):
        if not await owner_only(i): return
        row=settings(i.guild_id)
        await i.response.send_message(f"Channel: {row[0]} | {row[1]} joins in {row[2]} seconds. Alerts only." if row and row[0] else "Raid alerts disabled.",ephemeral=True)

    tree.add_command(group,guild=guild)

async def observe(member):
    row=settings(member.guild.id)
    if not row or not row[0]: return
    channel,threshold,window=row
    count,alert=record_join(member.guild.id,member.id,time.time(),threshold,window)
    if alert:
        await send(member.guild,int(channel),"⚠ Heimdall | Join spike",f"{count} distinct accounts joined within {window} seconds. Review recent activity. No automatic punishment applied.",private=True)
