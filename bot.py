import os
import json
import logging
import time
import asyncio
import discord
from channel_compat import fetch_channels, channel_snapshot
from discord import app_commands
from layout import LAYOUT, STAFF, THEME, canonical

logging.basicConfig(level=logging.INFO)
from health_dashboard import install, database_status, worker_status
install()
GUILD_ID = int(os.environ["DISCORD_GUILD_ID"])
GUILD = discord.Object(id=GUILD_ID)
START = time.monotonic()
lock = asyncio.Lock()
intents = discord.Intents.default()
intents.members = True
intents.presences = True


class Guardian(discord.Client):
    async def close(self):
        watchdog.cancel()
        for _, _, worker in WORKERS:
            worker.cancel()
        await super().close()

    async def setup_hook(self):
        commands = await tree.sync(guild=GUILD)
        logging.info('Synced %s commands to guild %s', len(commands), GUILD_ID)
        twitch_poll.start()
        youtube_poll.start()
        audit_poll.start()
        patch_poll.start()
        release_poll.start()
        activity_poll.start()
        # discord.py constructs its dispatch future only inside a running loop.
        # Never instantiate a persistent View at synchronous module import.
        self.room_panel = room_panel_factory()
        self.room_panel.install_persistent()
        room_sweep.start()
        analytics_poll.start()
        backup_poll.start()
        service_poll.start()
        editing_poll.start()
        watchdog.start()


client = Guardian(intents=intents, enable_debug_events=True)


class GuardianTree(app_commands.CommandTree):
    async def interaction_check(self, interaction):
        logging.info("Command received: guild=%s command=%s", interaction.guild_id, (interaction.data or {}).get("name"))
        return True

    async def on_error(self, interaction, error):
        logging.error("Command failed: %s", (interaction.data or {}).get("name"), exc_info=(type(error), error, error.__traceback__))
        if not interaction.response.is_done():
            try:
                await interaction.response.send_message("Guardian encountered a command error. Check deployment logs.", ephemeral=True)
            except discord.HTTPException:
                logging.exception("Could not send command error response")
        else:
            try:
                await interaction.followup.send("Guardian encountered a command error. Check deployment logs.", ephemeral=True)
            except discord.HTTPException:
                logging.exception("Could not send command error followup")


tree = GuardianTree(client)


@client.event
async def on_ready():
    logging.info("Guardian ready: bot=%s guilds=%s configured=%s", client.user.id, [g.id for g in client.guilds], GUILD_ID)


@client.event
async def on_socket_raw_receive(message):
    # Never log raw payloads, interaction tokens or message content.
    if not isinstance(message, str):
        return
    try:
        event = json.loads(message)
    except (ValueError, TypeError):
        return
    if event.get("t") == "INTERACTION_CREATE":
        data = event.get("d") or {}
        logging.info("Gateway INTERACTION_CREATE: guild=%s application=%s type=%s", data.get("guild_id"), data.get("application_id"), data.get("type"))


@tree.command(name="ping", guild=GUILD, description="Minimal Guardian connectivity test")
async def ping(i: discord.Interaction):
    logging.info("Ping callback entered")
    await i.response.send_message("Pong!", ephemeral=True)
    logging.info("Ping response sent")


setup = app_commands.Group(name="setup", description="Administrator server setup")
server = app_commands.Group(name="server", description="Server inspection")


def is_authorized_server_admin(i):
    """Allow the configured guild owner or a member with the Administrator permission."""
    permissions = getattr(i.user, "guild_permissions", None)
    return bool(
        i.guild_id == GUILD_ID
        and i.guild is not None
        and (
            i.user.id == i.guild.owner_id
            or getattr(permissions, "administrator", False)
        )
    )


async def owner_only(i):
    if not is_authorized_server_admin(i):
        await i.response.send_message(
            "Only the configured server owner or a server Administrator can use this command.",
            ephemeral=True,
        )
        return False
    return True


@setup.command(name="preview", description="Preview proposed layout; no changes")
async def preview(i: discord.Interaction):
    if not await owner_only(i):
        return
    e = discord.Embed(title="Asgard Guardian | Layout preview", color=THEME)
    for category, texts, voices in LAYOUT:
        e.add_field(name=category, value="\n".join(["# " + x for x in texts] + ["Voice: " + x for x in voices]), inline=False)
    e.add_field(name=STAFF[0], value="Deferred until staff permissions are approved.", inline=False)
    e.set_footer(text="Existing channels are preserved; no roles or permissions are changed.")
    await i.response.send_message(embed=e, ephemeral=True)


@setup.command(name="apply", description="Create missing public-layout channels only")
async def apply(i: discord.Interaction, confirm: bool):
    if not await owner_only(i):
        return
    if not confirm:
        await i.response.send_message("Run preview first, then explicitly confirm.", ephemeral=True)
        return
    await i.response.defer(ephemeral=True)
    async with lock:
        created = []
        skipped = []
        try:
            channels = await fetch_channels(i.guild)
            for name, texts, voices in LAYOUT:
                matches = [c for c in channels if isinstance(c, discord.CategoryChannel) and canonical(c.name) == name]
                if len(matches) > 1:
                    skipped.append(name + " (ambiguous)")
                    continue
                if matches:
                    category = matches[0]
                else:
                    category = await i.guild.create_category(name, reason="Administrator-approved Guardian setup")
                    channels.append(category)
                    created.append(name)
                for names, cls, factory in [(texts, discord.TextChannel, category.create_text_channel), (voices, discord.VoiceChannel, category.create_voice_channel)]:
                    for channel_name in names:
                        existing = [c for c in channels if canonical(c.name) == channel_name]
                        if existing:
                            if not any(isinstance(c, cls) and c.category_id == category.id for c in existing):
                                skipped.append(channel_name + " (existing elsewhere or different type)")
                            continue
                        channel = await factory(channel_name, reason="Administrator-approved Guardian setup")
                        channels.append(channel)
                        created.append(channel_name)
        except discord.HTTPException as exc:
            logging.warning("Setup stopped: %s", exc)
            skipped.append("Setup stopped after partial changes; review and retry.")
        await i.followup.send("Created: " + str(len(created)) + "\n" + ("\n".join(created) or "None") + "\nReview: " + ("\n".join(skipped) or "None"), ephemeral=True)


@server.command(name="audit", description="Inspect roles and channel counts")
async def audit(i: discord.Interaction):
    if not await owner_only(i):
        return
    roles = sorted(i.guild.roles, key=lambda r: r.position, reverse=True)
    lines = [f"{r.name}: {r.id} | permissions={r.permissions.value}" for r in roles]
    await i.response.send_message(f"Channels: {len(i.guild.channels)} | Roles: {len(roles)}\n" + ("\n".join(lines))[:1700], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


@tree.command(name="health", guild=GUILD, description="Administrator service health dashboard")
async def health(i: discord.Interaction):
    if not await owner_only(i):
        return
    await i.response.defer(ephemeral=True)
    try:
        counts = await asyncio.to_thread(database_status, GUILD_ID)
        database = "Connected"
    except Exception:
        counts = None
        database = "Check failed; inspect deployment logs"
    e = discord.Embed(title="Asgard Guardian | System health", color=THEME,
        description=f"Gateway latency: {client.latency*1000:.0f} ms\nProcess uptime: {int(time.monotonic()-START)} seconds\nDatabase: {database}")
    for label, name, worker in WORKERS:
        e.add_field(name=label, value=worker_status(name, worker, counts), inline=False)
    e.add_field(name="Supervisor", value="Running" if watchdog.is_running() else "Stopped", inline=False)
    e.set_footer(text="Worker state is not proof of successful provider checks. Warning history resets on restart.")
    await i.response.send_message(embed=e, ephemeral=True)


from archive import register
register(server, owner_only, lock)
from roles import register as register_roles
register_roles(tree, GUILD, owner_only, lock)
tree.add_command(setup, guild=GUILD)
tree.add_command(server, guild=GUILD)
from members import register as register_members
register_members(client, tree, GUILD, owner_only, lock)
from moderation import register as register_moderation
register_moderation(tree, GUILD)
from raid import register as register_raid
register_raid(tree, GUILD, owner_only)
from automod import register as register_automod
register_automod(tree, GUILD, owner_only, lock)
from twitch import register as register_twitch
twitch_poll = register_twitch(client, tree, GUILD, owner_only)
from youtube import register as register_youtube
youtube_poll = register_youtube(client, tree, GUILD, owner_only)
from community import register as register_community
register_community(tree, GUILD, owner_only)
from staff import register as register_staff
register_staff(tree, GUILD, owner_only, lock)
from permissions import register as register_permissions
register_permissions(tree, GUILD, owner_only, lock)
from staff_access import register as register_staff_access
register_staff_access(tree, GUILD, owner_only, lock)
from audit_mirror import register as register_audit_mirror
audit_poll = register_audit_mirror(client, tree, GUILD, owner_only, lock)
from security import register as register_security
register_security(tree, GUILD, owner_only)
from patchnotes import register as register_patchnotes
patch_poll = register_patchnotes(client, tree, GUILD, owner_only, lock)
from updates import register as register_updates
register_updates(tree, GUILD, owner_only, lock)
from release_notes import register as register_release_notes
release_poll = register_release_notes(client, tree, GUILD, owner_only, lock)
from activity import register as register_activity
activity_poll = register_activity(client, tree, GUILD, owner_only, lock)
from nordic import register as register_nordic
register_nordic(tree, GUILD, owner_only, lock)
from community_posts import register as register_community_posts
register_community_posts(tree, GUILD, owner_only, lock)
from voice_rooms import register as register_rooms
room_sweep, room_voice, room_panel_factory = register_rooms(client, tree, GUILD, owner_only)
# Preserve the existing activity voice event handler.
_previous_voice = getattr(client, "on_voice_state_update", None)


@client.event
async def on_voice_state_update(member, before, after):
    if _previous_voice:
        await _previous_voice(member, before, after)
    await room_voice(member, before, after)


from analytics import register as register_analytics
analytics_poll, analytics_join, analytics_leave, analytics_voice, analytics_message = register_analytics(client, tree, GUILD, owner_only)


def chain_event(name, handler):
    previous = getattr(client, name, None)

    async def combined(*args):
        try:
            if previous:
                await previous(*args)
        finally:
            await handler(*args)
    combined.__name__ = name
    client.event(combined)


async def log_room_component(interaction):
    panel = getattr(client, "room_panel", None)
    if panel is not None:
        await panel.log_component(interaction)


chain_event("on_interaction", log_room_component)


for event, handler in (("on_member_join", analytics_join), ("on_member_remove", analytics_leave), ("on_voice_state_update", analytics_voice), ("on_message", analytics_message)):
    chain_event(event, handler)


from local_backups import register as register_backups
backup_poll = register_backups(client, tree, GUILD, owner_only)

from service_alerts import register as register_services
service_poll = register_services(client, tree, GUILD, owner_only)

from editing_notifications import register as register_editing
editing_poll = register_editing(client, tree, GUILD, owner_only)

from worker_supervisor import supervise
WORKERS = (
    ("Twitch", "twitch", twitch_poll), ("YouTube", "youtube", youtube_poll),
    ("Audit mirror", "audit_mirror", audit_poll), ("Patch notes", "patchnotes", patch_poll),
    ("Deployment announcements", "release_notes", release_poll), ("Member activity", "activity", activity_poll),
    ("Voice cleanup", "voice_rooms", room_sweep), ("Analytics", "analytics", analytics_poll),
    ("Backups", "local_backups", backup_poll), ("Service alerts", "service_alerts", service_poll),
    ("KingSmiley editing", "editing_notifications", editing_poll),
)
watchdog = supervise(client, [(name, worker) for _, name, worker in WORKERS])

if __name__ == "__main__":
    from archive import db
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token or GUILD_ID <= 0:
        raise SystemExit("Configure DISCORD_TOKEN and a valid DISCORD_GUILD_ID.")
    con = db()
    try:
        con.execute("SELECT 1")
        con.commit()
    finally:
        con.close()
    client.run(token)
