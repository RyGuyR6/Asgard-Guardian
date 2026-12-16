"""Additive cosmetic role provisioning. No privilege grants or assignments."""
import hashlib
import json
import discord
from discord import app_commands

ROLES = (
    ("Allfather", 0xE5E7EB),
    ("Jarl", 0x9333EA),
    ("Valkyrie", 0xA855F7),
    ("Einherjar", 0x7C3AED),
    ("Resident", 0xC4B5FD),
    ("New Arrival", 0x9CA3AF),
)

def plan(roles):
    return [(name, color, [r.id for r in roles if r.name.casefold() == name.casefold()]) for name,color in ROLES]

def fingerprint(guild_id, rows):
    return hashlib.sha256(json.dumps([guild_id, rows], sort_keys=True).encode()).hexdigest()[:16]

def register(tree, guild, owner_only, lock):
    group = app_commands.Group(name="roles", description="Owner-approved Viking role setup")

    @group.command(name="preview", description="Preview cosmetic roles without granting privileges")
    async def preview(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        rows = plan(await i.guild.fetch_roles())
        lines = [f"{name} | #{color:06X} | " + ("existing; unchanged" if ids else "create") for name,color,ids in rows]
        e = discord.Embed(title="Asgard Guardian | Viking roles", description="\n".join(lines), color=0x9333EA)
        e.add_field(name="Approval code", value=fingerprint(i.guild.id, rows))
        e.set_footer(text="No elevated permissions, assignments, or hierarchy changes.")
        await i.followup.send(embed=e, ephemeral=True)

    @group.command(name="apply", description="Create missing cosmetic roles with no permissions")
    async def apply(i: discord.Interaction, approval_code: str, confirm: bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            created = []
            try:
                rows = plan(await i.guild.fetch_roles())
                if fingerprint(i.guild.id, rows) != approval_code:
                    await i.followup.send("Plan changed or invalid code. Run /roles preview again.", ephemeral=True)
                    return
                if any(len(ids)>1 for _,_,ids in rows):
                    await i.followup.send("Ambiguous duplicate role names. Resolve before applying.", ephemeral=True)
                    return
                for name,color,ids in rows:
                    if not ids:
                        await i.guild.create_role(name=name, colour=discord.Colour(color), permissions=discord.Permissions.none(), hoist=False, mentionable=False, reason="Owner-approved cosmetic role setup")
                        created.append(name)
                await i.followup.send("Created: "+(", ".join(created) or "None")+". Existing roles unchanged. No privileges or assignments granted.", ephemeral=True)
            except discord.HTTPException:
                await i.followup.send("Setup stopped. Created: "+(", ".join(created) or "None")+". Run a fresh preview before retrying.", ephemeral=True)

    from role_management import register as register_management
    register_management(group, owner_only, lock)
    tree.add_command(group, guild=guild)
