"""Permission-gated moderation and persistent warning records."""
from datetime import timedelta
import discord
from discord import app_commands
from archive import db

def warnings(guild, member, record=None):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS warnings (id INTEGER PRIMARY KEY, guild TEXT, member TEXT, moderator TEXT, reason TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)")
        if record:
            con.execute("INSERT INTO warnings(guild,member,moderator,reason) VALUES (?,?,?,?)",(str(guild),str(member),str(record[0]),record[1]))
        return con.execute("SELECT id,reason,created FROM warnings WHERE guild=? AND member=? ORDER BY id DESC LIMIT 10",(str(guild),str(member))).fetchall()

def allowed(actor, target, bot, owner_id, permission):
    return (actor.id != target.id and target.id != owner_id and not target.bot
            and not target.guild_permissions.administrator
            and getattr(actor.guild_permissions,permission)
            and getattr(bot.guild_permissions,permission)
            and (actor.id == owner_id or actor.top_role > target.top_role)
            and bot.top_role > target.top_role)

def case_record(guild, member, actor, action, reason, case_id=None, status="pending"):
    con = db()
    try:
        with con:
            con.execute("CREATE TABLE IF NOT EXISTS moderation_cases (id INTEGER PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)")
            if case_id is None:
                return con.execute("INSERT INTO moderation_cases(guild,member,actor,action,reason,status) VALUES (?,?,?,?,?,?)", (str(guild),str(member),str(actor),action,reason,status)).lastrowid
            con.execute("UPDATE moderation_cases SET status=? WHERE guild=? AND id=?", (status,str(guild),case_id))
    finally:
        con.close()

def case_history(guild, member):
    con = db()
    try:
        with con:
            con.execute("CREATE TABLE IF NOT EXISTS moderation_cases (id INTEGER PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)")
            return con.execute("SELECT id,action,status,reason,created FROM moderation_cases WHERE guild=? AND member=? ORDER BY id DESC LIMIT 10",(str(guild),str(member))).fetchall()
    finally:
        con.close()

def register(tree, guild):
    group = app_commands.Group(name="mod",description="Permission-gated moderation")

    async def check(i, member, permission):
        if i.guild_id != guild.id or not isinstance(i.user,discord.Member) or not allowed(i.user,member,i.guild.me,i.guild.owner_id,permission):
            await i.response.send_message("Permission or hierarchy check failed.",ephemeral=True)
            return False
        return True

    @group.command(name="warn",description="Record a moderator warning")
    async def warn(i:discord.Interaction, member:discord.Member, reason:app_commands.Range[str,1,400], confirm:bool):
        if not await check(i,member,"moderate_members"): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        warnings(i.guild_id,member.id,(i.user.id,reason))
        await i.response.send_message("Warning recorded privately. No DM or automatic punishment issued.",ephemeral=True)

    @group.command(name="warnings",description="Review recent warnings")
    async def history(i:discord.Interaction, member:discord.Member):
        if i.guild_id != guild.id or not i.user.guild_permissions.moderate_members:
            await i.response.send_message("Moderator permission required.",ephemeral=True)
            return
        rows=warnings(i.guild_id,member.id)
        await i.response.send_message(("\n".join(f"#{n} | {date} UTC | {reason}" for n,reason,date in rows) or "No warnings.")[:1900],ephemeral=True,allowed_mentions=discord.AllowedMentions.none())

    @group.command(name="timeout",description="Temporarily restrict a member")
    async def timeout(i:discord.Interaction, member:discord.Member, minutes:app_commands.Range[int,1,10080], reason:app_commands.Range[str,1,400], confirm:bool):
        if not await check(i,member,"moderate_members"): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        try:
            await member.timeout(timedelta(minutes=minutes),reason=f"Guardian moderator {i.user.id}: {reason}")
            await i.followup.send("Timeout applied.",ephemeral=True)
        except discord.HTTPException:
            await i.followup.send("Discord rejected the timeout.",ephemeral=True)

    @group.command(name="untimeout",description="Remove a member timeout")
    async def untimeout(i:discord.Interaction, member:discord.Member, confirm:bool):
        if not await check(i,member,"moderate_members"): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        try:
            await member.timeout(None,reason=f"Guardian moderator {i.user.id}")
            await i.followup.send("Timeout removed.",ephemeral=True)
        except discord.HTTPException:
            await i.followup.send("Discord rejected the request.",ephemeral=True)

    async def execute(i, target, action, reason, operation):
        case = case_record(i.guild_id,target.id,i.user.id,action,reason)
        try:
            await operation(f"Guardian case #{case} | moderator {i.user.id}: {reason}")
        except discord.HTTPException:
            case_record(i.guild_id,target.id,i.user.id,action,reason,case,"failed")
            return await i.followup.send(f"Case #{case}: Discord rejected the action.",ephemeral=True)
        case_record(i.guild_id,target.id,i.user.id,action,reason,case,"applied")
        notified = False
        try:
            await target.send(f"Asgard moderation | Case #{case}\nAction: {action}\nReason: {reason}",allowed_mentions=discord.AllowedMentions.none())
            notified = True
        except discord.HTTPException:
            pass
        await i.followup.send(f"Case #{case}: {action} applied. Member DM: {'sent' if notified else 'unavailable'}.",ephemeral=True)

    async def punish(i, member, action, reason, confirm):
        permission = "kick_members" if action == "kick" else "ban_members"
        if not await check(i,member,permission): return
        if not confirm:
            return await i.response.send_message("Confirmation required. No action taken.",ephemeral=True)
        await i.response.defer(ephemeral=True)
        try:
            target = await i.guild.fetch_member(member.id)
            actor = await i.guild.fetch_member(i.user.id)
            bot = await i.guild.fetch_member(i.client.user.id)
        except discord.HTTPException:
            return await i.followup.send("Could not revalidate membership. No action taken.",ephemeral=True)
        if not allowed(actor,target,bot,i.guild.owner_id,permission):
            return await i.followup.send("Permission or hierarchy check failed.",ephemeral=True)
        async def operation(audit_reason):
            if action == "kick":
                await target.kick(reason=audit_reason)
            else:
                await target.ban(reason=audit_reason,delete_message_seconds=0)
        await execute(i,target,action,reason,operation)

    @group.command(name="kick",description="Kick a member with a recorded moderation case")
    async def kick(i:discord.Interaction, member:discord.Member, reason:app_commands.Range[str,1,400], confirm:bool):
        await punish(i,member,"kick",reason,confirm)

    @group.command(name="ban",description="Ban a member without deleting message history")
    async def ban(i:discord.Interaction, member:discord.Member, reason:app_commands.Range[str,1,400], confirm:bool):
        await punish(i,member,"ban",reason,confirm)

    @group.command(name="unban",description="Remove a ban by Discord user ID")
    async def unban(i:discord.Interaction, user_id:str, reason:app_commands.Range[str,1,400], confirm:bool):
        if i.guild_id != guild.id or not i.user.guild_permissions.ban_members or not i.guild.me.guild_permissions.ban_members:
            return await i.response.send_message("Ban Members permission required.",ephemeral=True)
        if not confirm or not user_id.isascii() or not user_id.isdecimal() or not 1 <= int(user_id) < 2**64:
            return await i.response.send_message("Valid user ID and confirmation required.",ephemeral=True)
        await i.response.defer(ephemeral=True)
        try:
            entry = await i.guild.fetch_ban(discord.Object(id=int(user_id)))
        except discord.HTTPException:
            return await i.followup.send("Could not verify an existing ban.",ephemeral=True)
        async def operation(audit_reason):
            await i.guild.unban(entry.user,reason=audit_reason)
        await execute(i,entry.user,"unban",reason,operation)

    @group.command(name="cases",description="Review recent advanced moderation cases by user ID")
    async def cases(i:discord.Interaction, user_id:str):
        if i.guild_id != guild.id or not i.user.guild_permissions.administrator:
            return await i.response.send_message("Administrator permission required.",ephemeral=True)
        if not user_id.isascii() or not user_id.isdecimal() or len(user_id)>20:
            return await i.response.send_message("Enter a Discord user ID.",ephemeral=True)
        rows=case_history(i.guild_id,user_id)
        await i.response.send_message(("\n".join(f"#{n} | {action} | {status} | {date} UTC | {reason}" for n,action,status,reason,date in rows) or "No advanced moderation cases.")[:1900],ephemeral=True,allowed_mentions=discord.AllowedMentions.none())

    tree.add_command(group,guild=guild)
