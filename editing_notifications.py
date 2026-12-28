"""Private KingSmiley editing workspace, scoped to the configured Asgard guild."""
from __future__ import annotations

import asyncio
from contextlib import closing
import logging
import os
import sqlite3
import time

import discord
from discord import app_commands
from discord.ext import tasks

from archive import db
from channel_compat import fetch_channels

CATEGORY = "👑・KINGSMILEY | EDITING"
ALERTS = "editing-notifications"
CHAT = "editing-chat"
HOOK = "Asgard Guardian · KingSmiley"
HEARTBEAT = "KingSmiley inventory · editing engine"
HOUR = 3600

def stored(guild_id):
    with closing(db()) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS editing_workspace (
            guild INTEGER PRIMARY KEY, editor INTEGER NOT NULL, creator INTEGER NOT NULL,
            category INTEGER NOT NULL, alerts INTEGER, chat INTEGER, hook INTEGER,
            created REAL NOT NULL, heartbeat REAL NOT NULL, notified REAL NOT NULL)""")
        row = con.execute("SELECT * FROM editing_workspace WHERE guild=?", (guild_id,)).fetchone()
        if row:
            return dict(zip(("guild","editor","creator","category","alerts","chat","hook","created","heartbeat","notified"),row))
        return None

def update(guild_id, **values):
    allowed = {"alerts", "chat", "hook", "heartbeat", "notified"}
    if not values or set(values)-allowed:
        raise ValueError("Invalid editing workspace update.")
    with closing(db()) as con, con:
        con.execute("UPDATE editing_workspace SET "+",".join(k+"=?" for k in values)+" WHERE guild=?", (*values.values(), guild_id))

def access_map(guild, editor, creator, bot, *, read_only=False):
    member = discord.PermissionOverwrite(view_channel=True, read_message_history=True,
        send_messages=not read_only, create_public_threads=False, create_private_threads=False)
    return {guild.default_role: discord.PermissionOverwrite(view_channel=False),
            editor: member, creator: member,
            bot: discord.PermissionOverwrite(view_channel=True, read_message_history=True,
                send_messages=True, manage_channels=True, manage_webhooks=True, embed_links=True)}

def is_private(channel, guild, row, bot_id):
    """Reject unknown overwrites or a changed default-role deny before sending or showing credentials."""
    if channel.guild.id != guild.id:
        return False
    allowed={row["editor"],row["creator"],bot_id}
    if channel.overwrites_for(guild.default_role).view_channel is not False:
        return False
    for target,ow in channel.overwrites.items():
        if target.id==guild.default_role.id:
            continue
        if target.id not in allowed or isinstance(target,discord.Role):
            return False
    return all(any(t.id==i and not isinstance(t,discord.Role) and ow.view_channel is True
                   for t,ow in channel.overwrites.items()) for i in allowed)

async def fetch_workspace(guild, row, bot_id):
    category=await guild.fetch_channel(row["category"])
    if not isinstance(category,discord.CategoryChannel) or not is_private(category,guild,row,bot_id):
        raise ValueError("Editing category permissions changed. Review them before connecting.")
    result=[category]
    for key in ("alerts","chat"):
        if not row[key]:
            result.append(None);continue
        channel=await guild.fetch_channel(row[key])
        if not isinstance(channel,discord.TextChannel) or channel.category_id!=category.id or not is_private(channel,guild,row,bot_id):
            raise ValueError("Editing channel permissions changed. Review them before connecting.")
        result.append(channel)
    return result

async def provision(guild, editor, creator):
    if editor.id==creator.id or editor.bot or creator.bot or editor.guild.id!=guild.id or creator.guild.id!=guild.id:
        raise ValueError("Choose two distinct human members of Asgard.")
    bot=guild.me
    if not bot or not bot.guild_permissions.manage_channels or not bot.guild_permissions.manage_webhooks:
        raise ValueError("Guardian needs Manage Channels and Manage Webhooks.")
    row=stored(guild.id)
    if row and (row["editor"],row["creator"])!=(editor.id,creator.id):
        raise ValueError("A different editing workspace is already registered. Existing channels were left untouched.")
    if row is None:
        channels=await fetch_channels(guild)
        if any(isinstance(c,discord.CategoryChannel) and c.name==CATEGORY for c in channels):
            raise ValueError("A category with this name already exists. Guardian will not take it over.")
        category=await guild.create_category(CATEGORY,overwrites=access_map(guild,editor,creator,bot),reason="Private KingSmiley editing workspace")
        now=time.time()
        with closing(db()) as con,con:
            con.execute("INSERT INTO editing_workspace VALUES (?,?,?,?,NULL,NULL,NULL,?,?,0)",
                        (guild.id,editor.id,creator.id,category.id,now,now))
        row=stored(guild.id)
    category,alerts,chat=await fetch_workspace(guild,row,bot.id)
    if not alerts:
        alerts=await guild.create_text_channel(ALERTS,category=category,overwrites=access_map(guild,editor,creator,bot,read_only=True),
            topic="KingSmiley recording batches, eight-hour inventory, low supply and review alerts.",
            reason="Private KingSmiley editing workspace")
        update(guild.id,alerts=alerts.id)
    if not chat:
        chat=await guild.create_text_channel(CHAT,category=category,overwrites=access_map(guild,editor,creator,bot),
            topic="Editing requests, feedback and publishing plans.",
            reason="Private KingSmiley editing workspace")
        update(guild.id,chat=chat.id)
    row=stored(guild.id)
    _,alerts,chat=await fetch_workspace(guild,row,bot.id)
    if not row["hook"]:
        # Never adopt an unrelated webhook; resume only one created by Guardian.
        hooks=[h for h in await alerts.webhooks() if h.name==HOOK and h.user and h.user.id==bot.id]
        if len(hooks)>1:raise ValueError("Multiple Guardian editing webhooks found. Review the integrations.")
        hook=hooks[0] if hooks else await alerts.create_webhook(name=HOOK,reason="KingSmiley editing engine notifications")
        update(guild.id,hook=hook.id)
    logging.info("KingSmiley private editing workspace ready: guild=%s category=%s alerts=%s",guild.id,category.id,alerts.id)
    return alerts,chat

def register(client,tree,guild_ref,owner_only):
    group=app_commands.Group(name="editing",description="Private KingSmiley editing notifications")
    lock=asyncio.Lock()

    @group.command(name="setup",description="Create or finish your private KingSmiley editing workspace")
    @app_commands.describe(creator="KingSmiley's Discord member account")
    async def setup(i:discord.Interaction,creator:discord.Member):
        if not await owner_only(i):return
        await i.response.defer(ephemeral=True)
        try:
            async with lock:alerts,chat=await provision(i.guild,i.user,creator)
        except (ValueError,discord.HTTPException,discord.InvalidData,sqlite3.Error) as exc:
            # Never include HTTP request values or webhook secrets in a command response.
            logging.warning("Editing setup stopped: %s",type(exc).__name__)
            if isinstance(exc,ValueError):
                message=str(exc)
            elif isinstance(exc,discord.InvalidData):
                message="Discord returned an unsupported channel. Existing channels were left untouched."
            elif isinstance(exc,sqlite3.Error):
                message="Guardian could not save the editing workspace. Check its database before retrying."
            else:
                message="Discord refused setup. Review Guardian's channel permissions and retry."
            return await i.followup.send(message,ephemeral=True)
        await i.followup.send(f"Private workspace ready: {alerts.mention} and {chat.mention}. Run /editing link to connect your editing PC. Server administrators can inherently view private Discord channels.",ephemeral=True,allowed_mentions=discord.AllowedMentions.none())

    @group.command(name="link",description="Show the editing webhook privately to the designated editor")
    async def link(i:discord.Interaction):
        if i.guild_id!=guild_ref.id:return await i.response.send_message("Use this in Asgard.",ephemeral=True)
        row=stored(i.guild_id)
        if not row or row["editor"]!=i.user.id:
            return await i.response.send_message("Only the designated editor can retrieve the connection.",ephemeral=True)
        await i.response.defer(ephemeral=True)
        try:
            async with lock:
                _,alerts,_=await fetch_workspace(i.guild,row,client.user.id)
                hooks=await alerts.webhooks() if alerts else []
                hook=next((h for h in hooks if h.id==row["hook"] and h.user and h.user.id==client.user.id),None)
                if not hook or not hook.token:raise ValueError("Editing webhook unavailable. Check the channel's integrations.")
                url=hook.url
                await i.followup.send("Copy this private webhook URL into the editing dashboard under Settings → Discord notifications. Keep it secret and do not paste it into a channel.\n`"+url+"`",ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
        except (ValueError,discord.HTTPException):
            await i.followup.send("Unable to retrieve the private webhook. Check category permissions and the channel's integrations.",ephemeral=True)

    @tasks.loop(minutes=30)
    async def monitor():
        guild=client.get_guild(guild_ref.id)
        if not guild or not client.user:return
        try:
            async with lock:
                row=stored(guild.id)
                # Optional exact IDs supplied by owner for unattended initial setup.
                if not row and os.environ.get("KINGSMILEY_DISCORD_ID","").isdigit():
                    creator=await guild.fetch_member(int(os.environ["KINGSMILEY_DISCORD_ID"]))
                    editor=await guild.fetch_member(int(os.environ.get("KINGSMILEY_EDITOR_ID",str(guild.owner_id))))
                    await provision(guild,editor,creator)
                    row=stored(guild.id)
                if not row or not row["alerts"] or not row["hook"]:return
                _,channel,_=await fetch_workspace(guild,row,client.user.id)
                heartbeat=row["heartbeat"]
                async for message in channel.history(limit=100):
                    if message.webhook_id!=row["hook"]:continue
                    if any(e.footer and e.footer.text==HEARTBEAT for e in message.embeds):
                        heartbeat=max(heartbeat,message.created_at.timestamp())
                        break
                if heartbeat>row["heartbeat"]:update(guild.id,heartbeat=heartbeat,notified=0.)
                now=time.time()
                if now-heartbeat>=9*HOUR and (heartbeat>row["heartbeat"] or now-row["notified"]>=8*HOUR):
                    stamp=int(heartbeat)
                    await channel.send(embed=discord.Embed(title="Editing PC / NAS check overdue",color=0xE6A23C,
                        description=f"No fresh inventory report since <t:{stamp}:R>. The current remaining clip count is unknown. Check that the editing PC, dashboard and source connection are running."),
                        allowed_mentions=discord.AllowedMentions.none())
                    update(guild.id,notified=now)
        except (ValueError,discord.HTTPException,discord.InvalidData,OSError,sqlite3.Error):
            logging.warning("KingSmiley editing workspace unavailable; check registered members, permissions or Discord connection.")

    @monitor.before_loop
    async def ready():
        await client.wait_until_ready()

    tree.add_command(group,guild=guild_ref)
    return monitor
