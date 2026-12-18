"""Persistent, opt-in native Discord audit log mirror."""
import logging
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from members import private_log
from layout import THEME

log = logging.getLogger(__name__)


def state(guild, update=None):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS audit_mirror (guild TEXT PRIMARY KEY, channel TEXT NOT NULL, cursor TEXT NOT NULL)")
        if update is not None:
            con.execute("INSERT OR REPLACE INTO audit_mirror VALUES (?,?,?)", (str(guild), str(update[0]), str(update[1])))
        row = con.execute("SELECT channel,cursor FROM audit_mirror WHERE guild=?", (str(guild),)).fetchone()
    return tuple(map(int, row)) if row else (0, 0)


def describe(value):
    if isinstance(value, discord.Permissions):
        return ", ".join(name for name, enabled in value if enabled) or "None"
    try:
        return str(value)
    except Exception:
        return "Unavailable"


def safe_attr(entry, name, default=None):
    try:
        return getattr(entry, name, default)
    except Exception:
        log.debug("Could not resolve audit entry attribute %s", name, exc_info=True)
        return default


def render(entry):
    action = safe_attr(entry, "action")
    action_name = getattr(action, "name", "unknown").replace("_", " ").title()
    e = discord.Embed(
        title="Allfather's Audit Log | " + action_name,
        color=THEME,
        timestamp=safe_attr(entry, "created_at"),
    )

    actor_id = safe_attr(entry, "user_id")
    actor = safe_attr(entry, "user")
    if actor is None:
        actor_text = f"Unknown (ID {actor_id})" if actor_id is not None else "Unknown"
    else:
        actor_text = f"{actor} (ID {actor_id})" if actor_id is not None else str(actor)
    e.add_field(name="Performed by", value=actor_text[:1024], inline=False)

    target_id = safe_attr(entry, "_target_id")
    target = safe_attr(entry, "target")
    if target is not None:
        target_id = safe_attr(target, "id", target_id)
        target_text = f"{target} (ID {target_id})" if target_id is not None else str(target)
    elif target_id is not None:
        target_text = f"Unresolved target (ID {target_id})"
    else:
        target_text = "No target was provided for this audit entry."
    e.add_field(name="Target", value=target_text[:1024], inline=False)

    reason = safe_attr(entry, "reason")
    if reason:
        e.add_field(name="Reason", value=str(reason)[:1024], inline=False)
    try:
        before = dict(safe_attr(entry, "before", {}) or {})
        after = dict(safe_attr(entry, "after", {}) or {})
        changes = [
            f"{key}: {describe(before.get(key))} → {describe(after.get(key))}"
            for key in sorted(before.keys() | after.keys())
        ]
    except Exception:
        log.warning("Could not render audit entry changes: entry=%s", safe_attr(entry, "id"), exc_info=True)
        changes = ["Change details were unavailable."]
    if changes:
        e.add_field(name="Changes", value="\n".join(changes)[:1024], inline=False)
    e.set_footer(text=f"Asgard Guardian • Audit entry {safe_attr(entry, 'id', 'unknown')}")
    return e


def register(client, tree, guild, owner_only, lock):
    group = app_commands.Group(name="auditlog", description="Native Discord audit mirror")

    @group.command(name="configure", description="Enable private audit mirror from now or disable")
    async def configure(i: discord.Interaction, confirm: bool, channel: discord.TextChannel = None):
        if not await owner_only(i):
            return
        if not confirm:
            await i.response.send_message("Confirmation required. Omit channel to disable.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            try:
                if channel is None:
                    state(i.guild_id, (0, 0))
                else:
                    current = await i.guild.fetch_channel(channel.id)
                    if not isinstance(current, discord.TextChannel) or not private_log(current):
                        raise ValueError("Choose a restricted administrator-only log channel.")
                    cursor = discord.utils.time_snowflake(discord.utils.utcnow(), high=True)
                    state(i.guild_id, (current.id, cursor))
                await i.followup.send("Audit mirror configured. New entries only; prior history is not imported.", ephemeral=True)
            except (ValueError, discord.HTTPException) as exc:
                await i.followup.send(str(exc), ephemeral=True)

    @group.command(name="status", description="Show audit mirror destination and cursor")
    async def status(i: discord.Interaction):
        if not await owner_only(i):
            return
        channel, cursor = state(i.guild_id)
        await i.response.send_message(f"Destination: {channel or 'Disabled'}\nLast cursor: {cursor}\nWorker running: {poll.is_running()}", ephemeral=True)

    @tasks.loop(seconds=30)
    async def poll():
        try:
            async with lock:
                g = client.get_guild(guild.id)
                if g is None:
                    return
                channel_id, cursor = state(g.id)
                if not channel_id:
                    return
                channel = await g.fetch_channel(channel_id)
                if not isinstance(channel, discord.TextChannel) or not private_log(channel):
                    log.warning("Audit mirror paused: destination not private")
                    return
                async for entry in g.audit_logs(limit=50, after=discord.Object(id=cursor), oldest_first=True):
                    await channel.send(embed=render(entry), allowed_mentions=discord.AllowedMentions.none())
                    state(g.id, (channel_id, entry.id))
        except Exception:
            log.exception("Audit mirror cycle failed; retry next cycle")

    @poll.before_loop
    async def ready():
        await client.wait_until_ready()

    tree.add_command(group, guild=guild)
    return poll
