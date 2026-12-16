"""Owner-selected staff chat access; sensitive log channels remain restricted."""
import discord
from discord import app_commands
from layout import STAFF, canonical
from channel_compat import fetch_channels
from role_management import validate_role,policy_permissions

def eligible(role):
    return role.name == "Valkyrie" and role.permissions.value==policy_permissions(role.name).value

def register(tree,guild,owner_only,lock):
    group=app_commands.Group(name="staffaccess",description="Owner-approved staff chat access")
    @group.command(name="grant",description="Grant selected staff role access to staff-chat only")
    async def grant(i:discord.Interaction,role:discord.Role,confirm:bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirm to grant all holders of this role access to staff-chat.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            try:
                roles=await i.guild.fetch_roles()
                current=next((r for r in roles if r.id==role.id),None)
                if current is None: raise ValueError("Role missing.")
                validate_role(i.guild,current,roles)
                if not eligible(current): raise ValueError("Only policy-compliant Valkyrie needs this grant; Administrator already bypasses channel restrictions.")
                channels=await fetch_channels(i.guild)
                parents={c.id:c for c in channels if isinstance(c,discord.CategoryChannel)}
                matches=[c for c in channels if isinstance(c,discord.TextChannel) and canonical(c.name)=="staff-chat" and c.category_id in parents and canonical(parents[c.category_id].name)==STAFF[0]]
                if len(matches)!=1: raise ValueError("Expected exactly one staff-chat in the staff category.")
                channel=matches[0]
                if channel.overwrites_for(i.guild.default_role).view_channel is not False:
                    raise ValueError("Staff chat is not restricted.")
                await channel.set_permissions(current,view_channel=True,send_messages=True,read_message_history=True,reason="Owner-approved staff chat access")
                await i.followup.send("Staff chat access granted. Sensitive logs unchanged.",ephemeral=True)
            except (ValueError,discord.HTTPException) as exc:
                await i.followup.send("Grant not confirmed: "+str(exc),ephemeral=True)
    tree.add_command(group,guild=guild)
