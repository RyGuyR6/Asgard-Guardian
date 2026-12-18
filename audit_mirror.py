"""Persistent, opt-in native Discord audit log mirror."""
import logging
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from members import private_log
from layout import THEME

log = logging.getLogger(__name__)

CHANGE_LABELS = {
    "bitrate": "Bitrate",
    "flags": "Channel flags",
    "name": "Name",
    "nsfw": "Age restriction",
    "overwrites": "Permission overrides",
    "parent_id": "Category ID",
    "slowmode_delay": "Slowmode",
    "topic": "Topic",
    "type": "Channel type",
    "user_limit": "User limit",
}


def state(guild, update=None):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS audit_mirror (guild TEXT PRIMARY KEY, channel TEXT NOT NULL, cursor TEXT NOT NULL)")
        if update is not None:
            con.execute("INSERT OR REPLACE INTO audit_mirror VALUES (?,?,?)", (str(guild), str(update[0]), str(update[1])))
        row = con.execute("SELECT channel,cursor FROM audit_mirror WHERE guild=?", (str(guild),)).fetchone()
    return tuple(map(int, row)) if row else (0, 0)


def safe_attr(entry, name, default=None):
    try:
        return getattr(entry, name, default)
    except Exception:
        log.debug("Could not resolve audit entry attribute %s", name, exc_info=True)
        return default


def permission_names(flags):
    try:
        return [name.replace("_", " ") for name, enabled in flags if enabled]
    except Exception:
        return []


def describe_overwrites(value):
    try:
        items = list(value.items()) if isinstance(value, dict) else list(value)
    except Exception:
        return "Permission details unavailable"
    rendered = []
    for item in items[:8]:
        try:
            target, overwrite = item
            target_id = getattr(target, "id", None)
            target_name = getattr(target, "display_name", None) or getattr(target, "name", None)
            target_kind = "member" if target.__class__.__name__ == "Member" else "role"
            subject = f"{target_kind} {target_name}" if target_name else f"{target_kind} ID {target_id or 'unknown'}"
            allow, deny = overwrite.pair()
            allowed = permission_names(allow)
            denied = permission_names(deny)
            details = []
            if allowed:
                details.append("allow " + ", ".join(allowed[:6]))
            if denied:
                details.append("deny " + ", ".join(denied[:6]))
            rendered.append(subject + (": " + "; ".join(details) if details else ": no explicit permissions"))
        except Exception:
            rendered.append("Permission override details unavailable")
    if len(items) > 8:
        rendered.append(f"and {len(items) - 8} more")
    return "\n".join(rendered) or "No overrides"


def describe(value, key=None):
    if value is None:
        return "None"
    if key == "overwrites":
        return describe_overwrites(value)
    if isinstance(value, discord.PermissionOverwrite):
        allow, deny = value.pair()
        allowed = permission_names(allow)
        denied = permission_names(deny)
        details = []
        if allowed:
            details.append("allow " + ", ".join(allowed[:8]))
        if denied:
            details.append("deny " + ", ".join(denied[:8]))
        return "; ".join(details) if details else "No explicit permissions"
    if isinstance(value, discord.Permissions):
        return ", ".join(permission_names(value)) or "No permissions"
    if key == "bitrate" and isinstance(value, (int, float)):
        return f"{value / 1000:g} kbps"
    if key == "user_limit" and value == 0:
        return "Unlimited"
    if key == "slowmode_delay" and isinstance(value, (int, float)):
        return "Off" if value == 0 else f"{value} seconds"
    if key == "type":
        return str(getattr(value, "name", value)).replace("_", " ").title()
    if value.__class__.__name__ == "ChannelFlags":
        if getattr(value, "value", None) == 0:
            return "Default"
    try:
        return str(value)
    except Exception:
        return "Unavailable"


def target_label(entry, target, target_id, action_name):
    target_type = safe_attr(entry, "target_type")
    kind = getattr(target_type, "name", str(target_type)) if target_type else ""
    if target is not None:
        target_id = safe_attr(target, "id", target_id)
        name = safe_attr(target, "display_name") or safe_attr(target, "name")
        if name:
            if isinstance(target, (discord.Member, discord.User)):
                kind = "Member"
            elif isinstance(target, discord.Role):
                kind = "Role"
            elif isinstance(target, discord.abc.GuildChannel):
                kind = "Channel"
            elif kind:
                kind = kind.replace("_", " ").title()
            else:
                kind = next((candidate for candidate in ("channel", "role", "member", "guild", "invite", "webhook") if candidate in action_name.lower()), "Target").title()
            return f"{kind}: {name}" + (f" (ID {target_id})" if target_id is not None else "")
    if target_id is None:
        return "Not provided"
    if not kind:
        kind = next((candidate for candidate in ("channel", "role", "member", "guild", "invite", "webhook") if candidate in action_name.lower()), "target")
    return f"{kind.replace('_', ' ').title()} ID {target_id} (not resolved)"

def render(entry):
    action = safe_attr(entry, "action")
    action_name = getattr(action, "name", "unknown").replace("_", " ").title()
    e = discord.Embed(title=action_name, color=THEME, timestamp=safe_attr(entry, "created_at"))

    actor_id = safe_attr(entry, "user_id")
    actor = safe_attr(entry, "user")
    actor_name = (
        safe_attr(actor, "display_name")
        or safe_attr(actor, "name")
        or (str(actor) if actor is not None else None)
        or "Unknown"
    )
    actor_text = f"{actor_name} (ID {actor_id})" if actor_id is not None else actor_name

    target_id = safe_attr(entry, "_target_id")
    target = safe_attr(entry, "target")
    target_text = target_label(entry, target, target_id, action_name)
    reason = safe_attr(entry, "reason")
    description = f"**Performed by:** {actor_text[:180]}\n**Target:** {target_text[:220]}"
    if reason:
        description += f"\n**Reason:** {str(reason)[:500]}"
    e.description = description[:1000]

    try:
        before = dict(safe_attr(entry, "before", {}) or {})
        after = dict(safe_attr(entry, "after", {}) or {})
        keys = sorted(before.keys() | after.keys())
        changes = []
        for key in keys:
            label = CHANGE_LABELS.get(key, key.replace("_", " ").capitalize())
            old = describe(before[key], key) if key in before else "Not set"
            new = describe(after[key], key) if key in after else "Removed"
            changes.append(f"• **{label}:** {old} → {new}")
    except Exception:
        log.warning("Could not render audit entry changes: entry=%s", safe_attr(entry, "id"), exc_info=True)
        changes = ["Change details unavailable."]
    if changes:
        lines = []
        for line in changes[:8]:
            candidate = "\n".join(lines + [line])
            if len(candidate) > 1000:
                break
            lines.append(line)
        omitted = len(changes) - len(lines)
        if omitted:
            lines.append(f"…and {omitted} more change(s).")
        e.add_field(name="Changes", value="\n".join(lines)[:1024], inline=False)
    e.set_footer(text=f"Audit entry {safe_attr(entry, 'id', 'unknown')} • Asgard Guardian")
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
