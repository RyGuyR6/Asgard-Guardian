"""Explicit, additive permission grants to owner-selected staff roles."""
import hashlib
import json
import discord
from discord import app_commands
from role_management import validate_role, policy_permissions

def approval(guild,role,desired):
    return hashlib.sha256(json.dumps([guild,role.id,role.name,role.permissions.value,role.position,desired]).encode()).hexdigest()[:16]

def target_permissions(role):
    if role.name not in ("Jarl","Valkyrie"):
        raise ValueError("Only Jarl and Valkyrie are eligible.")
    desired=policy_permissions(role.name)
    if role.name != "Jarl" and role.permissions.value & ~desired.value:
        raise ValueError("Existing permissions exceed policy; review manually.")
    return discord.Permissions(role.permissions.value | desired.value)

def register(tree,guild,owner_only,lock):
    group=app_commands.Group(name="permissions",description="Owner-approved staff role grants")

    async def resolve(i,role):
        roles=await i.guild.fetch_roles()
        current=next((r for r in roles if r.id==role.id),None)
        if current is None: raise ValueError("Role not found.")
        validate_role(i.guild,current,roles)
        desired=target_permissions(current)
        if desired.value & ~i.guild.me.guild_permissions.value and not i.guild.me.guild_permissions.administrator:
            raise ValueError("Guardian lacks permissions required for this grant.")
        return current,desired

    @group.command(name="preview",description="Preview grants to a selected staff role")
    async def preview(i:discord.Interaction,role:discord.Role):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        try:
            current,desired=await resolve(i,role)
            grants=[name for name,value in desired if value and not getattr(current.permissions,name)]
            await i.followup.send(f"Role: {current.name} ({current.id})\nNew grants: {', '.join(grants) or 'none'}\nAll current role holders inherit grants. Administrator bypasses private channels and permits role management. No hierarchy or assignment changes.\nApproval code: {approval(i.guild_id,current,desired.value)}",ephemeral=True)
        except (ValueError,discord.HTTPException) as exc:
            await i.followup.send(str(exc),ephemeral=True)

    @group.command(name="apply",description="Apply reviewed grants to selected staff role")
    async def apply(i:discord.Interaction,role:discord.Role,approval_code:str,confirm:bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            try:
                current,desired=await resolve(i,role)
                if approval(i.guild_id,current,desired.value)!=approval_code:
                    raise ValueError("Role or plan changed. Run preview again.")
                await current.edit(permissions=desired,reason="Owner-approved Guardian role policy")
                await i.followup.send("Staff role policy applied. Existing holders inherit these grants.",ephemeral=True)
            except (ValueError,discord.HTTPException) as exc:
                await i.followup.send("Grant not confirmed: "+str(exc),ephemeral=True)
    tree.add_command(group,guild=guild)
