"""Opt-in official Statuspage incident alerts."""
import asyncio
import json
import os
import time
import logging
from datetime import datetime, timezone
from contextlib import closing
import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from layout import THEME, canonical

SOURCES={"Discord":"https://discordstatus.com/api/v2/incidents/unresolved.json"}
RIOT_URL="https://na1.api.riotgames.com/lol/status/v4/platform-data"
RIOT="League of Legends NA"
LINKS={"Discord":"https://discordstatus.com/",RIOT:"https://status.riotgames.com/lol?region=na1"}
def riot_incidents(data):
    if not isinstance(data,dict) or str(data.get("id","")).lower()!="na1":
        raise ValueError("Unexpected Riot platform")
    result={}
    for kind in ("maintenances","incidents"):
        entries=data[kind]
        if not isinstance(entries,list):raise ValueError("Invalid Riot status list")
        for entry in entries:
            state=entry.get("maintenance_status") if kind=="maintenances" else entry.get("incident_severity")
            if kind=="maintenances" and state=="complete":continue
            titles=entry["titles"]
            title=next((x["content"] for x in titles if x["locale"]=="en_US"),None)
            if not title: title=next((x["content"] for x in titles),kind)
            result[kind+":"+str(entry["id"])]={"name":str(title),"status":str(state or kind),"updated":str(entry.get("updated_at") or "")}
    return result

def incident_embed(service,event,preview=False,avatar=None):
    value=event["value"]
    removed=event["removed"]
    status=str(value.get("status","Unknown"))
    color=0x94A3B8 if removed else (0xEF4444 if status.lower() in {"critical","major","major_outage"} else 0xF59E0B)
    e=discord.Embed(title=("⚪  Incident no longer listed" if removed else "⚠️  Service incident update"),color=color,url=LINKS[service],
        description=("**PREVIEW — simulated event**\n" if preview else "")+str(value["name"])[:1000],timestamp=datetime.now(timezone.utc))
    e.set_author(name="MIMIR • "+service,icon_url=avatar)
    art=os.getenv("SERVICE_ICON_DISCORD" if service=="Discord" else "SERVICE_ICON_LEAGUE","").strip()
    if art.startswith("https://"):e.set_thumbnail(url=art)
    e.add_field(name="Provider status",value="No longer listed" if removed else status.replace("_"," ").title()[:100])
    e.add_field(name="Monitoring",value="Official provider feed")
    if removed:e.add_field(name="Note",value="Check the provider for confirmed resolution.",inline=False)
    e.set_footer(text="Asgard Guardian • "+("Preview" if preview else "Delivered at"))
    return e

def incident_view(service):
    view=discord.ui.View(timeout=None)
    view.add_item(discord.ui.Button(label="Official service status",url=LINKS[service],emoji="🔗"))
    return view

MIMIR="📜・MIMIR | PATCH NOTES"

def schema(c):
        c.execute("CREATE TABLE IF NOT EXISTS service_config (guild TEXT PRIMARY KEY, channel TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS service_state (guild TEXT, service TEXT, incidents TEXT, PRIMARY KEY(guild,service))")
        c.execute("CREATE TABLE IF NOT EXISTS service_outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, guild TEXT NOT NULL, service TEXT NOT NULL, payload TEXT NOT NULL)")
def sql(statement,args=()):
    with closing(db()) as c,c:
        schema(c)
        return c.execute(statement,args).fetchall()

def record(gid,service,current):
    with closing(db()) as c,c:
        schema(c)
        row=c.execute("SELECT incidents FROM service_state WHERE guild=? AND service=?",(gid,service)).fetchone()
        if row:
            old=json.loads(row[0])
            events=[{"removed":False,"value":v} for k,v in current.items() if old.get(k)!=v]
            events.extend({"removed":True,"value":v} for k,v in old.items() if k not in current)
            c.executemany("INSERT INTO service_outbox(guild,service,payload) VALUES (?,?,?)",[(gid,service,json.dumps(e)) for e in events])
        c.execute("INSERT OR REPLACE INTO service_state VALUES (?,?,?)",(gid,service,json.dumps(current)))

def reset(gid,channel):
    with closing(db()) as c,c:
        schema(c)
        c.execute("INSERT OR REPLACE INTO service_config VALUES (?,?)",(gid,str(channel)))
        c.execute("DELETE FROM service_state WHERE guild=?",(gid,))
        c.execute("DELETE FROM service_outbox WHERE guild=?",(gid,))


def register(client,tree,guild,owner_only):
    import json
    group=app_commands.Group(name="services",description="Gaming service incident alerts")
    gid=str(guild.id)
    lock=asyncio.Lock()
    checks={}
    retry_at=0.0
    def destination():
        rows=sql("SELECT channel FROM service_config WHERE guild=?",(gid,))
        return int(rows[0][0]) if rows else 0
    def safe(c):
        return isinstance(c,discord.TextChannel) and c.category and canonical(c.category.name)==MIMIR
    @group.command(name="configure",description="Enable service alerts in Mimir; omit channel to disable")
    async def configure(i:discord.Interaction,confirm:bool,channel:discord.TextChannel=None):
        if not await owner_only(i):return
        if not confirm or (channel and not safe(channel)):
            return await i.response.send_message("Confirm and select a Mimir text channel.",ephemeral=True)
        async with lock:
            reset(gid,channel.id if channel else 0)
        await i.response.send_message("Service alerts enabled; initial scan establishes baseline; pending alerts cleared." if channel else "Service alerts disabled; pending alerts cleared.",ephemeral=True)
    @group.command(name="status",description="Show configured monitoring and official status links")
    async def status(i:discord.Interaction):
        if not await owner_only(i):return
        rows=sql("SELECT service,incidents FROM service_state WHERE guild=?",(gid,))
        states=dict(rows)
        lines=[f"Monitoring: {'enabled' if destination() else 'disabled'}","Discord: "+(str(len(json.loads(states["Discord"])))+" last observed unresolved incidents" if "Discord" in states else "awaiting baseline"),"Riot key: "+("configured" if os.getenv("RIOT_API_KEY") else "missing"),"League NA: "+(str(len(json.loads(states[RIOT])))+" last observed entries" if RIOT in states else "awaiting baseline"),"Other services: manual official links only","Riot: https://status.riotgames.com/","Ubisoft: https://www.ubisoft.com/en-us/game/rainbow-six/siege/status","EA: https://help.ea.com/en/help/faq/are-ea-servers-down/","Steam: https://store.steampowered.com/stats/"]
        lines.append("Pending notifications: "+str(sql("SELECT COUNT(*) FROM service_outbox WHERE guild=?",(gid,))[0][0]))
        lines.extend(f"{name}: {state}" for name,state in checks.items())
        await i.response.send_message("\n".join(lines),ephemeral=True)
    @group.command(name="preview",description="Privately preview a simulated service alert")
    @app_commands.choices(service=[app_commands.Choice(name=x,value=x) for x in LINKS])
    async def preview(i:discord.Interaction,service:str,removed:bool=False):
        if not await owner_only(i):return
        if service not in LINKS:return
        await i.response.send_message(embed=incident_embed(service,{"removed":removed,"value":{"name":"Example service disruption","status":"investigating"}},True,client.user.display_avatar.url),view=incident_view(service),ephemeral=True)
    @tasks.loop(minutes=5)
    async def poll():
        nonlocal retry_at
        async with lock:
            channel=destination()
            g=client.get_guild(guild.id)
            if not channel or not g or g.unavailable:return
            try:
                c=await g.fetch_channel(channel)
                if not safe(c):return
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                    sources=dict(SOURCES)
                    key=os.getenv("RIOT_API_KEY","").strip()
                    if key and time.monotonic()>=retry_at:sources[RIOT]=RIOT_URL
                    for service,url in sources.items():
                        try:
                            async with session.get(url,allow_redirects=False,headers={"X-Riot-Token":key} if service==RIOT else {}) as response:
                                if service==RIOT and response.status==429:
                                    try: delay=max(300,int(response.headers.get("Retry-After","300")))
                                    except ValueError: delay=300
                                    retry_at=time.monotonic()+delay
                                response.raise_for_status()
                                if response.status!=200:raise ValueError("Unexpected status")
                                raw=bytearray()
                                async for chunk in response.content.iter_chunked(65536):
                                    raw.extend(chunk)
                                    if len(raw)>2000000:raise ValueError("Response too large")
                                data=json.loads(raw)
                            if service==RIOT:current=riot_incidents(data)
                            else:
                                incidents=data["incidents"]
                                if not isinstance(incidents,list):raise ValueError("Invalid incident list")
                                current={x["id"]:{"name":x["name"],"status":x["status"]} for x in incidents}
                            record(gid,service,current)
                            checks[service]="Last successful scan <t:"+str(int(time.time()))+":R>"
                        except Exception as exc:
                            checks[service]="Last scan failed ("+type(exc).__name__+(f" HTTP {exc.status}" if isinstance(exc,aiohttp.ClientResponseError) else "")+")"
                            logging.warning("Service scan failed: %s %s",service,checks[service])
                for oid,service,payload in sql("SELECT id,service,payload FROM service_outbox WHERE guild=? ORDER BY id LIMIT 20",(gid,)):
                    try:
                        event=json.loads(payload)
                        e=incident_embed(service,event,avatar=client.user.display_avatar.url)
                        await c.send(embed=e,view=incident_view(service),allowed_mentions=discord.AllowedMentions.none())
                        sql("DELETE FROM service_outbox WHERE guild=? AND id=?",(gid,oid))
                    except Exception:
                        logging.exception("Service notification delivery failed; retained for retry")
                        break
            except Exception:logging.exception("Service monitoring failed")
    @poll.before_loop
    async def ready():await client.wait_until_ready()
    tree.add_command(group,guild=guild)
    return poll
