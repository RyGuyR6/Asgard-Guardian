"""Read-only deployment security preflight."""
import discord
from channel_compat import fetch_channels, channel_snapshot
from discord import app_commands
from roles import ROLES
from role_management import policy_permissions
from layout import STAFF, canonical
from members import private_log

def role_findings(roles,bot_role,administrator):
    findings=[]
    if not administrator: findings.append("Guardian lacks Administrator.")
    selected=[]
    for name,_ in ROLES:
        matches=[r for r in roles if r.name.casefold()==name.casefold()]
        if len(matches)!=1:
            findings.append(f"{name}: missing or ambiguous.")
            continue
        role=matches[0]
        selected.append(role)
        if role.managed or role.is_default(): findings.append(f"{name}: not a custom unmanaged role.")
        if name!="Allfather" and role>=bot_role: findings.append(f"{name}: must be below Guardian.")
        if name=="Allfather" and role<=bot_role: findings.append("Allfather: expected above Guardian.")
        if name=="Allfather": continue
        desired=policy_permissions(name)
        if name=="Jarl":
            if not role.permissions.administrator: findings.append("Jarl: Administrator not enabled.")
        elif role.permissions.value!=desired.value:
            findings.append(f"{name}: permissions differ from policy.")
    if any(a<=b for a,b in zip(selected,selected[1:])):
        findings.append("Custom roles are not in the planned descending hierarchy.")
    return findings

def register(tree,guild,owner_only):
    group=app_commands.Group(name="security",description="Read-only deployment checks")
    @group.command(name="preflight",description="Check role hierarchy and staff privacy")
    async def preflight(i:discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        try:
            g=i.guild
            roles=await g.fetch_roles()
            me=await g.fetch_member(i.client.user.id)
            findings=role_findings(roles,me.top_role,me.guild_permissions.administrator)
            channels=await fetch_channels(g)
            cats=[c for c in channels if isinstance(c,discord.CategoryChannel) and canonical(c.name)==STAFF[0]]
            if len(cats)!=1: findings.append("Staff category missing or ambiguous.")
            else:
                for name in STAFF[1]:
                    matches=[c for c in channels if isinstance(c,discord.TextChannel) and canonical(c.name)==name and c.category_id==cats[0].id]
                    if len(matches)!=1:
                        findings.append(f"{name}: missing or ambiguous.")
                        continue
                    c=matches[0]
                    if name!="staff-chat" and not private_log(c): findings.append(f"{name}: restricted log check failed.")
                    if name=="staff-chat":
                        if c.overwrites_for(g.default_role).view_channel is not False:
                            findings.append("staff-chat: everyone denial missing.")
                        for target,overwrite in c.overwrites.items():
                            if overwrite.view_channel is not True: continue
                            if isinstance(target,discord.Role):
                                if not target.permissions.administrator and not (target.name=="Valkyrie" and target.permissions.value==policy_permissions("Valkyrie").value):
                                    findings.append("staff-chat: unexpected role access.")
                            elif target.id not in (g.owner_id,me.id):
                                findings.append("staff-chat: unexpected member access.")
            msg="\n".join(findings) if findings else "No issues found by these checks."
            await i.followup.send(("Security preflight (read-only):\n"+msg+"\nAdministrator bypasses channel restrictions. This is not a complete effective-permission audit.")[:1900],ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            await i.followup.send("Preflight incomplete: Discord request failed.",ephemeral=True)
    tree.add_command(group,guild=guild)
