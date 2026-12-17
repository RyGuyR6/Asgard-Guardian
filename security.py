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
    @group.command(name="audit",description="Inspect effective member access and privileged roles")
    async def audit(i:discord.Interaction):
        if not await owner_only(i):return
        await i.response.defer(ephemeral=True)
        import io
        from layout import LAYOUT, small
        from archive import ARCHIVE
        try:
            g=i.guild
            roles=await g.fetch_roles()
            channels=await fetch_channels(g)
            members=[m async for m in g.fetch_members(limit=None)]
            me=next(m for m in members if m.id==i.client.user.id)
            findings=role_findings(roles,me.top_role,me.guild_permissions.administrator)
            notes=[]
            privileged=("administrator","manage_roles","manage_channels","manage_guild","manage_webhooks")
            for role in roles:
                grants=[p for p in privileged if getattr(role.permissions,p)]
                if grants:
                    holders=sum(role.id in {r.id for r in m.roles} for m in members)
                    notes.append(f"Privileged role {role.name} ({role.id}): {', '.join(grants)}; {holders} holders")
                    if role.name not in ("Jarl","Allfather") and role.id not in {r.id for r in me.roles}:
                        findings.append(f"Review unexpected privileged role: {role.name} ({role.id})")
            for m in members:
                if m.id!=g.owner_id and m.id!=me.id and m.guild_permissions.administrator:
                    notes.append(f"Administrator: {m.display_name} ({m.id}); bypasses channel restrictions")
                    if not m.bot and not any(r.name=="Jarl" for r in m.roles):
                        findings.append(f"Review administrator without Jarl: {m.display_name} ({m.id})")
            cats={c.id:c for c in channels if isinstance(c,discord.CategoryChannel)}
            for c in channels:
                if not isinstance(c,(discord.TextChannel,discord.VoiceChannel,discord.CategoryChannel,discord.ForumChannel,discord.StageChannel)):
                    notes.append(f"Not evaluated: {c.name} ({c.id})")
                    continue
                parent=c if isinstance(c,discord.CategoryChannel) else cats.get(c.category_id)
                name=canonical(parent.name) if parent else ""
                restricted=name==STAFF[0] or name.startswith(ARCHIVE)
                gates=name==LAYOUT[0][0]
                longhouse=name==LAYOUT[3][0]
                if restricted and c.overwrites_for(g.default_role).view_channel is not False:
                    findings.append(f"Review missing everyone view denial: {c.name} ({c.id})")
                if longhouse and isinstance(c,discord.VoiceChannel):
                    visible=sum(c.permissions_for(m).view_channel for m in members if not m.bot)
                    connect=sum(c.permissions_for(m).connect for m in members if not m.bot)
                    notes.append(f"Voice {c.name} ({c.id}): {visible} humans can view; {connect} can connect")
                if restricted or gates:
                    unexpected=[]
                    for m in members:
                        if m.id==g.owner_id or m.guild_permissions.administrator or m.id==me.id:continue
                        p=c.permissions_for(m)
                        staff_chat=canonical(c.name)=="staff-chat" and name==STAFF[0]
                        allowed=staff_chat and any(r.name=="Valkyrie" for r in m.roles)
                        if (restricted and p.view_channel and not allowed) or (gates and p.view_channel and (p.send_messages or p.send_messages_in_threads or p.create_public_threads or p.create_private_threads)):
                            unexpected.append(str(m.id))
                    if unexpected:
                        findings.append(f"Review effective access: {c.name} ({c.id}), {len(unexpected)} unexpected members: {', '.join(unexpected)}")
                if not isinstance(c,discord.CategoryChannel) and not c.permissions_synced:
                    notes.append(f"Unsynced overrides: {c.name} ({c.id}); review if intentional")
                for target,overwrite in c.overwrites.items():
                    grants=[p for p in privileged if getattr(overwrite,p,None) is True]
                    if grants:notes.append(f"Explicit privileged override: {c.name} ({c.id}), target {target.id}: {', '.join(grants)}")
            report="Guardian permissions audit — read only\n"+f"Members fetched: {len(members)}; channels fetched: {len(channels)}\n\nFindings (review, not automatic fixes):\n"+("\n".join(findings) or "No findings in evaluated checks.")+"\n\nInventory and review notes:\n"+("\n".join(notes) or "None")+"\n\nLimitations: effective permissions use Discord.py and cached role resolution; concurrent changes, unsupported channels, threads, unresolved overwrites and integration-specific behavior may not be covered. Administrator bypasses restrictions. Review intentional exceptions before changing access."
            payload=report.encode("utf-8")
            if len(payload)>7_000_000:
                await i.followup.send("Audit exceeded attachment limit; report incomplete.",ephemeral=True)
                return
            embed=discord.Embed(title="Asgard Guardian | Permissions audit",description=f"{len(findings)} review findings; {len(notes)} inventory notes. Full private report attached.",color=0xF59E0B if findings else 0x9333EA)
            await i.followup.send(embed=embed,file=discord.File(io.BytesIO(payload),filename="guardian-permissions-audit.txt"),ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
        except Exception:
            import logging
            logging.exception("Permissions audit incomplete")
            await i.followup.send("Audit incomplete; check Railway logs. No permissions changed.",ephemeral=True)
    tree.add_command(group,guild=guild)
