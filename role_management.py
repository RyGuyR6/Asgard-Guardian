"""Owner-only member role management with explicit permission policy."""
import discord
from discord import app_commands

ASSIGNABLE = ("Jarl", "Valkyrie", "Einherjar", "Resident", "New Arrival")
# Explicit grants only. Jarl does not receive Administrator or Manage Roles.
POLICY = {"Jarl": ("manage_channels", "manage_messages", "moderate_members", "view_audit_log"),
          "Valkyrie": ("manage_messages", "moderate_members"),
          "Einherjar": (), "Resident": (), "New Arrival": ()}

def policy_permissions(name):
    return discord.Permissions(**{p: True for p in POLICY[name]})

def validate_role(guild, role, roles):
    if role.name not in ASSIGNABLE or role.managed or role.is_default():
        raise ValueError("Select an unmanaged Viking role other than Allfather.")
    if sum(r.name.casefold() == role.name.casefold() for r in roles) != 1:
        raise ValueError("Ambiguous role name.")
    if guild.me is None or role >= guild.me.top_role or not guild.me.guild_permissions.manage_roles:
        raise ValueError("Guardian needs Manage Roles and a higher role.")

def register(group, owner_only, lock):
    async def change(i, member, role, confirm, remove):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            try:
                roles = await i.guild.fetch_roles()
                current = next((r for r in roles if r.id == role.id), None)
                if current is None: raise ValueError("Role no longer exists.")
                validate_role(i.guild, current, roles)
                target = await i.guild.fetch_member(member.id)
                if target.bot or target.id == i.guild.owner_id:
                    raise ValueError("Bot and owner assignments are excluded.")
                if target.top_role >= i.guild.me.top_role:
                    raise ValueError("Target is above Guardian in the hierarchy.")
                if not remove and current.permissions.value & ~policy_permissions(current.name).value:
                    raise ValueError("Role has permissions outside the proposed policy. Review manually.")
                if remove:
                    await target.remove_roles(current, reason=f"Guardian owner {i.user.id}")
                else:
                    await target.add_roles(current, reason=f"Guardian owner {i.user.id}")
                await i.followup.send(f"{'Removed' if remove else 'Assigned'} {current.name} {'from' if remove else 'to'} {target.display_name}.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
            except (ValueError, discord.HTTPException) as e:
                await i.followup.send("No confirmed change: "+str(e), ephemeral=True)

    @group.command(name="assign", description="Assign a Viking role to a selected member")
    async def assign(i: discord.Interaction, member: discord.Member, role: discord.Role, confirm: bool):
        await change(i, member, role, confirm, False)

    @group.command(name="remove", description="Remove a Viking role from a selected member")
    async def remove(i: discord.Interaction, member: discord.Member, role: discord.Role, confirm: bool):
        await change(i, member, role, confirm, True)

    @group.command(name="inspect", description="Inspect selected member roles")
    async def inspect(i: discord.Interaction, member: discord.Member):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        target = await i.guild.fetch_member(member.id)
        await i.followup.send(("Roles for "+target.display_name+":\n"+"\n".join(r.name for r in target.roles))[:1900], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @group.command(name="policy", description="Preview proposed role permission policy")
    async def policy(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.send_message("\n".join(name+": "+(", ".join(perms) or "No explicit grants") for name,perms in POLICY.items())+"\nPolicy preview only; existing permissions are unchanged.", ephemeral=True)
