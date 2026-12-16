"""Opt-in member lifecycle notifications and default roles."""
import logging
import hashlib
import discord
from discord import app_commands
from archive import db
from layout import THEME
from channel_compat import fetch_channels, UnknownChannel

log = logging.getLogger(__name__)

def config(guild_id, values=None):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS member_config (guild TEXT PRIMARY KEY, welcome TEXT, logs TEXT, role TEXT)")
        if values is not None:
            con.execute("INSERT OR REPLACE INTO member_config VALUES (?,?,?,?)", (str(guild_id), *values))
        row = con.execute("SELECT welcome, logs, role FROM member_config WHERE guild=?", (str(guild_id),)).fetchone()
    return tuple(int(x) if x else None for x in row) if row else (None,None,None)

def safe_default(role, guild):
    return (role is not None and role.name == "New Arrival" and not role.managed
            and not role.is_default() and role.permissions.value == 0
            and guild.me is not None and guild.me.guild_permissions.manage_roles
            and role < guild.me.top_role)

def has_role_grants(channel, role):
    if isinstance(channel, UnknownChannel):
        return any(int(o["type"]) == 0 and int(o["id"]) == role.id and int(o["allow"]) != 0
                   for o in channel.raw.get("permission_overwrites", []))
    return channel.overwrites_for(role).pair()[0].value != 0

def private_log(channel):
    # Conservative: require explicit everyone denial and no non-admin human grants.
    if channel is None or channel.overwrites_for(channel.guild.default_role).view_channel is not False:
        return False
    for target, overwrite in channel.overwrites.items():
        if overwrite.view_channel is True:
            if isinstance(target, discord.Role):
                if not target.permissions.administrator:
                    return False
            elif target.id != channel.guild.owner_id and target.id != channel.guild.me.id:
                return False
    return True

async def send(guild, channel_id, title, description, private=False):
    if not channel_id: return
    try:
        channel = await guild.fetch_channel(channel_id)
        if not isinstance(channel, discord.TextChannel) or (private and not private_log(channel)):
            log.warning("Notification channel unavailable or not private")
            return
        await channel.send(embed=discord.Embed(title=title, description=description, color=THEME),
                           allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.exception("Member notification failed")

def eligible(member, guild):
    return not member.bot and member.id != guild.owner_id and all(r.id == guild.id for r in member.roles) and len(member._roles) == 0

def safe_resident(role, guild):
    return (role is not None and role.name == "Resident" and not role.managed
            and not role.is_default() and role.permissions.value == 0
            and guild.me is not None and guild.me.guild_permissions.manage_roles
            and role < guild.me.top_role)

async def backfill_plan(guild):
    roles = [r for r in await guild.fetch_roles() if r.name.casefold() == "resident"]
    role = roles[0] if len(roles) == 1 else None
    if not safe_resident(role, guild) or any(has_role_grants(c, role) for c in await fetch_channels(guild)):
        return None, [], ""
    ids = sorted([m.id async for m in guild.fetch_members(limit=None) if eligible(m, guild)])
    code = hashlib.sha256(f"{guild.id}:{role.id}:{ids}".encode()).hexdigest()[:16]
    return role, ids, code

def register(client, tree, guild, owner_only, lock):
    group = app_commands.Group(name="members", description="Owner-only member automation")

    @group.command(name="configure", description="Set welcome, private logs and optional New Arrival role")
    async def configure(i: discord.Interaction, confirm: bool, welcome: discord.TextChannel = None, logs: discord.TextChannel = None, default_role: discord.Role = None):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required. Omitted options are disabled.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            if logs and not private_log(logs):
                await i.followup.send("Log channel must explicitly deny everyone and allow only administrators or Guardian.", ephemeral=True)
                return
            if default_role and not safe_default(default_role,i.guild):
                await i.followup.send("Select a manageable New Arrival role with zero explicit permissions.", ephemeral=True)
                return
            if default_role and any(has_role_grants(c, default_role) for c in await fetch_channels(i.guild)):
                await i.followup.send("Default role has channel-specific grants; review manually.", ephemeral=True)
                return
            config(i.guild.id, tuple(str(x.id) if x else None for x in (welcome,logs,default_role)))
            await i.followup.send("Member automation saved. Omitted options disabled.", ephemeral=True)

    @group.command(name="backfill-preview", description="Preview Resident assignment to members without roles")
    async def backfill_preview(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        async with lock:
            role, ids, code = await backfill_plan(i.guild)
        if role is None:
            await i.followup.send("A unique, manageable Resident role with zero permissions and no channel grants is required.", ephemeral=True)
            return
        names = ", ".join(f"<@{m}>" for m in ids[:30])
        await i.followup.send(f"Eligible: {len(ids)} members. Role: {role.name}. Approval: {code}\\n{names}\\nShowing up to 30 members. No changes made.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @group.command(name="backfill", description="Assign Resident to existing members without roles")
    async def backfill(i: discord.Interaction, approval_code: str, confirm: bool):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        if not confirm:
            await i.followup.send("Confirmation required.", ephemeral=True)
            return
        async with lock:
            role, ids, code = await backfill_plan(i.guild)
            if role is None or code != approval_code:
                await i.followup.send("Plan changed or unsafe. Run backfill-preview again.", ephemeral=True)
                return
            assigned = skipped = failed = 0
            for member_id in ids:
                try:
                    member = await i.guild.fetch_member(member_id)
                    if not eligible(member, i.guild):
                        skipped += 1
                        continue
                    fresh = next((r for r in await i.guild.fetch_roles() if r.id == role.id), None)
                    if not safe_resident(fresh, i.guild) or any(has_role_grants(c, fresh) for c in await fetch_channels(i.guild)):
                        skipped += 1
                        continue
                    await member.add_roles(fresh, reason="Guardian approved Resident backfill", atomic=True)
                    assigned += 1
                except discord.HTTPException:
                    failed += 1
                    log.exception("Default role backfill failed for %s", member_id)
            await i.followup.send(f"Assigned: {assigned}; skipped: {skipped}; failed: {failed}.", ephemeral=True)

    @group.command(name="status", description="Show member automation configuration")
    async def status(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        w,l,r = config(i.guild.id)
        await i.followup.send(f"Welcome: {w or 'Disabled'}\nPrivate logs: {l or 'Disabled'}\nDefault role: {r or 'Disabled'}", ephemeral=True)

    @client.event
    async def on_member_join(member):
        if member.guild.id != guild.id or member.bot: return
        try:
            from raid import observe
            await observe(member)
        except Exception:
            log.exception("Raid observation failed")
        w,l,r = config(member.guild.id)
        outcome = "Default role disabled."
        if r:
            try:
                roles = await member.guild.fetch_roles()
                role = next((x for x in roles if x.id == r),None)
                channels = await fetch_channels(member.guild)
                if safe_default(role,member.guild) and not any(has_role_grants(c, role) for c in channels):
                    await member.add_roles(role,reason="Guardian configured default role")
                    outcome = "Default role assigned."
                else:
                    outcome = "Default role skipped: safety check failed."
            except discord.HTTPException:
                outcome = "Default role assignment failed."
                log.exception("Default role assignment failed")
        await send(member.guild,w,"⚔ Welcome to Asgard",f"Welcome, {discord.utils.escape_markdown(member.display_name)}! Visit the rules and make yourself at home.")
        await send(member.guild,l,"Member joined",f"{member} ({member.id})\n{outcome}",private=True)

    @client.event
    async def on_member_remove(member):
        if member.guild.id != guild.id or member.bot: return
        _,l,_ = config(member.guild.id)
        await send(member.guild,l,"Member departed",f"{member} ({member.id})",private=True)

    tree.add_command(group,guild=guild)
