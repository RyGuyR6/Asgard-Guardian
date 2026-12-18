"""Administrator-approved community information posts."""
import discord
from discord import app_commands
from layout import THEME, canonical, LAYOUT
from channel_compat import fetch_channels
from archive import db

def register(tree,guild,owner_only,lock):
    group=app_commands.Group(name="communitypost",description="Publish Asgard information")
    async def publish(i,kind,confirm):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        async with lock:
            channels=await fetch_channels(i.guild)
            cats=[c for c in channels if isinstance(c,discord.CategoryChannel) and canonical(c.name)==LAYOUT[0][0]]
            if len(cats)!=1:
                await i.followup.send("Gates category missing or ambiguous.",ephemeral=True)
                return
            matches=[c for c in channels if isinstance(c,discord.TextChannel) and c.category_id==cats[0].id and canonical(c.name)==kind]
            if len(matches)!=1:
                await i.followup.send("Destination missing or ambiguous.",ephemeral=True)
                return
            dest=matches[0]
            if kind=="rules":
                e=discord.Embed(title="ᛏ ASGARD | THE CODE OF HONOR",description="**Honor the hall. Respect your fellow warriors.**\nEvery member is expected to uphold these rules.",color=THEME)
                for title,value in [
                    ("01 • Respect the realm","No harassment, threats, hate speech or targeted bullying."),
                    ("02 • Fight with honor","No cheating, exploiting, account theft or sharing cheats."),
                    ("03 • Keep the halls clean","No spam, scams, malicious links or explicit content."),
                    ("04 • Respect privacy","Do not share personal information without consent."),
                    ("05 • Use the right halls","Keep conversations in appropriate channels; respect voice chat."),
                    ("06 • Respect the guardians","Follow Discord's Terms and Community Guidelines. Staff may moderate violations; contact staff privately with concerns.")]:
                    e.add_field(name=title,value=value,inline=False)
            else:
                rules=next((c for c in channels if isinstance(c,discord.TextChannel) and c.category_id==cats[0].id and canonical(c.name)=="rules"),None)
                e=discord.Embed(title="ᛟ WELCOME TO ASGARD",description="**The gates of Asgard stand open.**\nWelcome, warrior, to our gaming community. Whether you come for ranked battles, friendships or a place to unwind, you belong in the hall.",color=THEME)
                e.add_field(name="⚔ Your first steps",value=("Read "+rules.mention if rules else "Read the rules")+" • Introduce yourself • Join the conversation",inline=False)
                e.add_field(name="🛡 Find your realm",value="Valhalla for community, Midgard for gaming, the Longhouse for voice, and Bifrost for creator updates.",inline=False)
                e.add_field(name="ᛟ New Arrival",value="New members receive the New Arrival role. Staff can help with questions.",inline=False)
            e.set_footer(text="ASGARD • Honor | Loyalty | Community")
            if not confirm:
                await i.followup.send("Preview only.",embed=e,ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
                return
            with db() as con:
                con.execute("CREATE TABLE IF NOT EXISTS community_posts (guild TEXT, kind TEXT, channel TEXT, message TEXT, PRIMARY KEY(guild,kind))")
                row=con.execute("SELECT channel,message FROM community_posts WHERE guild=? AND kind=?",(str(i.guild_id),kind)).fetchone()
            if row and row[0]!=str(dest.id):
                await i.followup.send("Previous post is in a different channel; review manually.",ephemeral=True)
                return
            message=None
            if row:
                try: message=await dest.fetch_message(int(row[1]))
                except discord.NotFound: pass
            if message:
                await message.edit(embed=e,allowed_mentions=discord.AllowedMentions.none())
            else:
                message=await dest.send(embed=e,allowed_mentions=discord.AllowedMentions.none())
            with db() as con:
                con.execute("INSERT OR REPLACE INTO community_posts VALUES (?,?,?,?)",(str(i.guild_id),kind,str(dest.id),str(message.id)))
            await i.followup.send(f"Published: {message.jump_url}",ephemeral=True)
    @group.command(name="status", description="Check whether the welcome and rules posts are published")
    async def status(i: discord.Interaction):
        if not await owner_only(i):
            return
        await i.response.defer(ephemeral=True)
        with db() as con:
            con.execute("CREATE TABLE IF NOT EXISTS community_posts (guild TEXT, kind TEXT, channel TEXT, message TEXT, PRIMARY KEY(guild,kind))")
            rows = dict((kind, (channel, message)) for kind, channel, message in con.execute(
                "SELECT kind,channel,message FROM community_posts WHERE guild=?", (str(i.guild_id),)
            ))
        lines = ["Community information posts:"]
        for kind, label in (("welcome", "Welcome post"), ("rules", "Rules post")):
            row = rows.get(kind)
            if not row:
                lines.append(f"{label}: Not published")
                continue
            channel_id, message_id = row
            try:
                dest = await i.guild.fetch_channel(int(channel_id))
                if not isinstance(dest, discord.TextChannel):
                    lines.append(f"{label}: saved destination is not a text channel (ID {channel_id})")
                    continue
                message = await dest.fetch_message(int(message_id))
                lines.append(f"{label}: live in {dest.mention} — {message.jump_url}")
            except discord.NotFound:
                lines.append(f"{label}: saved channel or post is missing (channel ID {channel_id})")
            except discord.HTTPException:
                lines.append(f"{label}: could not be checked (channel ID {channel_id})")
        await i.followup.send("\n".join(lines), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @group.command(name="rules",description="Preview or publish the rules post")
    async def rules(i:discord.Interaction,confirm:bool=False):
        await publish(i,"rules",confirm)
    @group.command(name="welcome",description="Preview or publish the welcome post")
    async def welcome(i:discord.Interaction,confirm:bool=False):
        await publish(i,"welcome",confirm)
    tree.add_command(group,guild=guild)
