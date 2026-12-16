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

def stream_embed(login,profile,stream=None,test=False):
    stream=stream or {}
    name=profile.get("display_name") or stream.get("user_name") or login
    url="https://www.twitch.tv/"+login
    e=discord.Embed(title=("TEST • " if test else "")+f"🟣 {name} is live!",description=(stream.get("title") or "Offline preview — no active stream")[:1000]+"\n\n[▶ Watch on Twitch]("+url+")"+("\n\nTest only — not a live announcement." if test else ""),url=url,color=THEME)
    e.set_author(name="ᛒ BIFROST | CREATOR SPOTLIGHT")
    e.add_field(name="Playing",value=(stream.get("game_name") or "Unavailable (offline preview)")[:1024])
    if profile.get("profile_image_url"): e.set_thumbnail(url=profile["profile_image_url"])
    if stream.get("thumbnail_url"): e.set_image(url=stream["thumbnail_url"].replace("{width}","1280").replace("{height}","720")+"?v="+stream["id"])
    e.set_footer(text="ASGARD • Supporting Our Creators")
    return e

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

    @group.command(name="testalert",description="Test a watched Twitch account and destination")
    async def testalert(i:discord.Interaction,username:str):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        try:
            login=normalize(username)
            row=next((r for r in subscriptions(i.guild_id) if r[0]==login),None)
            if not row: raise ValueError("Register the streamer first.")
            cid=os.getenv("TWITCH_CLIENT_ID")
            secret=os.getenv("TWITCH_CLIENT_SECRET")
            if not cid or not secret: raise ValueError("Missing Twitch credentials.")
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
                async with session.post("https://id.twitch.tv/oauth2/token",data={"client_id":cid,"client_secret":secret,"grant_type":"client_credentials"}) as response:
                    response.raise_for_status()
                    access=(await response.json())["access_token"]
                async with session.get("https://api.twitch.tv/helix/users",params={"login":login},headers={"Client-Id":cid,"Authorization":"Bearer "+access}) as response:
                    response.raise_for_status()
                    users=(await response.json())["data"]
                async with session.get("https://api.twitch.tv/helix/streams",params={"user_login":login},headers={"Client-Id":cid,"Authorization":"Bearer "+access}) as response:
                    response.raise_for_status()
                    streams=(await response.json())["data"]
            if not users: raise ValueError("Twitch account not found.")
            if not any(r[:2]==row[:2] for r in subscriptions(i.guild_id)): raise ValueError("Watch changed; retry.")
            dest=await i.guild.fetch_channel(int(row[1]))
            if not isinstance(dest,discord.TextChannel): raise ValueError("Invalid destination.")
            embed=stream_embed(login,users[0],streams[0] if streams else None,test=True)
            await dest.send(embed=embed,allowed_mentions=discord.AllowedMentions.none())
            await i.followup.send(f"Test delivered to {dest.mention}.",ephemeral=True)
        except ValueError as exc:
            await i.followup.send(str(exc),ephemeral=True)
        except (aiohttp.ClientError,TimeoutError,KeyError,discord.HTTPException):
            await i.followup.send("Test failed: check Twitch credentials, API and channel permissions.",ephemeral=True)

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
                pending=[login for login,channel,last in rows if login in live and live[login]["id"]!=last]
                profiles={}
                if pending:
                    async with session.get("https://api.twitch.tv/helix/users",params=[("login",login) for login in pending],headers={"Client-Id":cid,"Authorization":"Bearer "+token}) as response:
                        if response.status==401:
                            token=None
                            return
                        response.raise_for_status()
                        profiles={u["login"].lower():u for u in (await response.json())["data"]}
            g=client.get_guild(guild.id)
            if g is None: return
            for login,channel,last in rows:
                s=live.get(login)
                if not s or s["id"]==last: continue
                if (login,channel,last) not in subscriptions(guild.id): continue
                try:
                    dest=await g.fetch_channel(int(channel))
                    if not isinstance(dest,discord.TextChannel): continue
                    embed=stream_embed(login,profiles.get(login,{}),s)
                    await dest.send(embed=embed,allowed_mentions=discord.AllowedMentions.none())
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
