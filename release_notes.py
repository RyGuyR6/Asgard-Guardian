"""Opt-in deployed revision announcements to a restricted staff channel."""
import os
import logging
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from members import private_log
from layout import THEME, canonical

def state(guild,update=None):
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS release_state (guild TEXT PRIMARY KEY, channel TEXT, revision TEXT)")
        if update is not None:
            c.execute("INSERT OR REPLACE INTO release_state VALUES (?,?,?)",(str(guild),str(update[0]),update[1]))
        row=c.execute("SELECT channel,revision FROM release_state WHERE guild=?",(str(guild),)).fetchone()
    return (int(row[0]),row[1]) if row else (0,"")

def register(client,tree,guild,owner_only,lock):
    group=app_commands.Group(name="changelog",description="Private release announcements")
    @group.command(name="configure",description="Enable release announcements or omit channel to disable")
    async def configure(i:discord.Interaction,confirm:bool,channel:discord.TextChannel=None):
        if not await owner_only(i):return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            if channel:
                current=await i.guild.fetch_channel(channel.id)
                if not isinstance(current,discord.TextChannel) or canonical(current.name)!="change-log" or not private_log(current):
                    await i.followup.send("Choose the restricted change-log channel.",ephemeral=True)
                    return
            state(i.guild_id,(channel.id if channel else 0,""))
        await i.followup.send("Release announcements configured.",ephemeral=True)
    @tasks.loop(minutes=5)
    async def poll():
        try:
            revision=os.getenv("RAILWAY_GIT_COMMIT_SHA","")
            if not revision:return
            async with lock:
                g=client.get_guild(guild.id)
                if not g:return
                channel,last=state(g.id)
                if not channel or last==revision:return
                dest=await g.fetch_channel(channel)
                if not isinstance(dest,discord.TextChannel) or canonical(dest.name)!="change-log" or not private_log(dest):return
                message=os.getenv("RAILWAY_GIT_COMMIT_MESSAGE","").strip()
                e=discord.Embed(title="Asgard Guardian | Deployment update",description=(message[:1500] or "New deployed revision detected."),color=THEME,timestamp=discord.utils.utcnow())
                e.add_field(name="Revision",value=revision[:64])
                e.add_field(name="Review changes",value="https://github.com/RyGuyR6/Asgard-Guardian/commit/"+revision)
                e.set_footer(text="Deployment detected; server configuration changes may require /update preview.")
                await dest.send(embed=e,allowed_mentions=discord.AllowedMentions.none())
                state(g.id,(channel,revision))
        except Exception:
            logging.exception("Release announcement failed")
    @poll.before_loop
    async def ready():await client.wait_until_ready()
    tree.add_command(group,guild=guild)
    return poll
