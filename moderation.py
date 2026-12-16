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

    tree.add_command(group,guild=guild)
