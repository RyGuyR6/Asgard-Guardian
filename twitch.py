"""Twitch Helix polling with persistent per-stream announcement state."""
import os
import re
import logging
import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from layout import THEME

log=logging.getLogger(__name__)

def subscriptions(guild, login=None, channel=None, remove=False):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS twitch_watch (guild TEXT, login TEXT, channel TEXT, last_stream TEXT, PRIMARY KEY(guild,login))")
        if login and remove:
            con.execute("DELETE FROM twitch_watch WHERE guild=? AND login=?",(str(guild),login))
        elif login and channel:
            con.execute("INSERT INTO twitch_watch VALUES (?,?,?,NULL) ON CONFLICT(guild,login) DO UPDATE SET channel=excluded.channel",(str(guild),login,str(channel)))
        return con.execute("SELECT login,channel,last_stream FROM twitch_watch WHERE guild=? ORDER BY login",(str(guild),)).fetchall()

def mark(guild,login,channel,stream):
    with db() as con:
        con.execute("UPDATE twitch_watch SET last_stream=? WHERE guild=? AND login=? AND channel=?",(stream,str(guild),login,str(channel)))

def normalize(login):
    login=login.strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{1,25}",login):
        raise ValueError("Enter a Twitch username, not a URL.")
    return login

def register(client,tree,guild,owner_only):
    group=app_commands.Group(name="twitch",description="Owner-managed stream announcements")
    token=None

    @group.command(name="watch",description="Watch a Twitch username in a selected channel")
    async def watch(i:discord.Interaction,username:str,channel:discord.TextChannel,confirm:bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        try:
            login=normalize(username)
            rows=subscriptions(i.guild_id)
            if len(rows)>=50 and login not in {r[0] for r in rows}:
                raise ValueError("Maximum 50 streamers.")
            subscriptions(i.guild_id,login,channel.id)
            await i.response.send_message(f"Watching {login} in {channel.mention}. First live observation may announce an already-running stream.",ephemeral=True)
        except ValueError as exc:
            await i.response.send_message(str(exc),ephemeral=True)

    @group.command(name="unwatch",description="Stop watching a Twitch username")
    async def unwatch(i:discord.Interaction,username:str,confirm:bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        try:
            subscriptions(i.guild_id,normalize(username),remove=True)
            await i.response.send_message("Watch removed.",ephemeral=True)
        except ValueError as exc:
            await i.response.send_message(str(exc),ephemeral=True)

    @group.command(name="list",description="List watched streamers and configuration status")
    async def listing(i:discord.Interaction):
        if not await owner_only(i): return
        rows=subscriptions(i.guild_id)
        ready=bool(os.getenv("TWITCH_CLIENT_ID") and os.getenv("TWITCH_CLIENT_SECRET"))
        await i.response.send_message(("API credentials configured: "+str(ready)+"\n"+"\n".join(f"{u}: <#{c}>" for u,c,_ in rows))[:1900],ephemeral=True)

    @tasks.loop(minutes=2)
    async def poll():
        nonlocal token
        cid=os.getenv("TWITCH_CLIENT_ID")
        secret=os.getenv("TWITCH_CLIENT_SECRET")
        rows=subscriptions(guild.id)
        if not cid or not secret or not rows: return
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                if not token:
                    async with session.post("https://id.twitch.tv/oauth2/token",data={"client_id":cid,"client_secret":secret,"grant_type":"client_credentials"}) as response:
                        response.raise_for_status()
                        token=(await response.json())["access_token"]
                async with session.get("https://api.twitch.tv/helix/streams",params=[("user_login",r[0]) for r in rows]+[("first","100")],headers={"Client-Id":cid,"Authorization":"Bearer "+token}) as response:
                    if response.status==401:
                        token=None
                        return
                    response.raise_for_status()
                    live={s["user_login"].lower():s for s in (await response.json())["data"]}
            g=client.get_guild(guild.id)
            if g is None: return
            for login,channel,last in rows:
                s=live.get(login)
                if not s or s["id"]==last: continue
                if (login,channel,last) not in subscriptions(guild.id): continue
                try:
                    dest=await g.fetch_channel(int(channel))
                    if not isinstance(dest,discord.TextChannel): continue
                    url="https://www.twitch.tv/"+login
                    embed=discord.Embed(title=f"⚔ {login} is live!",description=s.get("title","")[:4096],url=url,color=THEME)
                    embed.add_field(name="Playing",value=(s.get("game_name") or "Unknown")[:1024])
                    await dest.send(url,embed=embed,allowed_mentions=discord.AllowedMentions.none())
                    mark(guild.id,login,channel,s["id"])
                except discord.HTTPException:
                    log.warning("Twitch announcement failed for %s",login)
        except (aiohttp.ClientError,TimeoutError,KeyError,ValueError):
            log.warning("Twitch polling failed; retry next cycle")

    @poll.before_loop
    async def before():
        await client.wait_until_ready()

    tree.add_command(group,guild=guild)
    return poll
