"""Owner-managed event announcements and persistent opt-in giveaways."""
import time
import secrets
import uuid
import discord
from discord import app_commands
from archive import db
from layout import THEME

def storage():
    con=db()
    con.execute("CREATE TABLE IF NOT EXISTS giveaways (guild TEXT, id TEXT, prize TEXT, ends INTEGER, winner TEXT, PRIMARY KEY(guild,id))")
    con.execute("CREATE TABLE IF NOT EXISTS giveaway_entries (guild TEXT, id TEXT, member TEXT, PRIMARY KEY(guild,id,member))")
    return con

def create(guild,prize,ends):
    key=uuid.uuid4().hex[:12]
    with storage() as con:
        con.execute("INSERT INTO giveaways VALUES (?,?,?,?,NULL)",(str(guild),key,prize,ends))
    return key

def enter(guild,key,member,now):
    with storage() as con:
        con.execute("BEGIN IMMEDIATE")
        row=con.execute("SELECT ends,winner FROM giveaways WHERE guild=? AND id=?",(str(guild),key)).fetchone()
        if not row or row[0]<=now or row[1] is not None: return False
        con.execute("INSERT OR IGNORE INTO giveaway_entries VALUES (?,?,?)",(str(guild),key,str(member)))
        return True

def draw(guild,key,now):
    with storage() as con:
        con.execute("BEGIN IMMEDIATE")
        row=con.execute("SELECT ends,winner FROM giveaways WHERE guild=? AND id=?",(str(guild),key)).fetchone()
        if not row or row[0]>now: raise ValueError("Unknown giveaway or entry period still open.")
        if row[1] is not None: return row[1]
        entries=con.execute("SELECT member FROM giveaway_entries WHERE guild=? AND id=?",(str(guild),key)).fetchall()
        winner=secrets.choice(entries)[0] if entries else "none"
        con.execute("UPDATE giveaways SET winner=? WHERE guild=? AND id=?",(winner,str(guild),key))
        return winner

def register(tree,guild,owner_only):
    events=app_commands.Group(name="event",description="Community event announcements")
    giveaways=app_commands.Group(name="giveaway",description="Free community giveaways")

    @events.command(name="announce",description="Post an event announcement")
    async def announce(i:discord.Interaction,channel:discord.TextChannel,title:str,details:str,confirm:bool):
        if not await owner_only(i): return
        if not confirm or not 1<=len(title)<=256 or not 1<=len(details)<=4096:
            await i.response.send_message("Confirm and provide a valid title and description.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        await channel.send(embed=discord.Embed(title=title,description=details,color=THEME),allowed_mentions=discord.AllowedMentions.none())
        await i.followup.send("Event announced.",ephemeral=True)

    @giveaways.command(name="start",description="Announce a free giveaway with an entry deadline")
    async def start(i:discord.Interaction,channel:discord.TextChannel,prize:str,minutes:int,confirm:bool):
        if not await owner_only(i): return
        if not confirm or not 1<=minutes<=10080 or not 1<=len(prize)<=500:
            await i.response.send_message("Confirm, provide a prize and duration of 1–10080 minutes.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        ends=int(time.time())+minutes*60
        key=create(i.guild_id,prize,ends)
        try:
            await channel.send(embed=discord.Embed(title="⚔ Asgard Giveaway",description=f"{prize}\nEntries close <t:{ends}:R>\nFree entry: /giveaway enter id:{key}",color=THEME),allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            await i.followup.send(f"Announcement failed; giveaway {key} was saved. Review before retrying.",ephemeral=True)
            return
        await i.followup.send(f"Giveaway ID: {key}",ephemeral=True)

    @giveaways.command(name="enter",description="Enter a free giveaway once")
    async def join(i:discord.Interaction,id:str):
        if i.guild_id!=guild.id or i.user.bot: return
        ok=enter(i.guild_id,id,i.user.id,int(time.time()))
        await i.response.send_message("Entry recorded (one per member)." if ok else "Giveaway unavailable or closed.",ephemeral=True)

    @giveaways.command(name="draw",description="Draw or retrieve the winner after the deadline")
    async def finish(i:discord.Interaction,id:str,confirm:bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        try:
            winner=draw(i.guild_id,id,int(time.time()))
            await i.response.send_message("No entries." if winner=="none" else f"Winner: <@{winner}>",ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
        except ValueError as exc:
            await i.response.send_message(str(exc),ephemeral=True)

    tree.add_command(events,guild=guild)
    tree.add_command(giveaways,guild=guild)
