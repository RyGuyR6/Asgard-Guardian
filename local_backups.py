"""Local, opt-in SQLite backups and server inventory snapshots."""
import asyncio
import json
import logging
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db, snapshot
from channel_compat import fetch_channels
from members import private_log
from layout import canonical, STAFF

def directory():
    p=Path(os.environ.get("DATABASE_PATH","/data/guardian.db")).resolve().parent/"guardian-backups"
    p.mkdir(mode=0o700,exist_ok=True)
    return p

def config(gid,channel=None):
    with closing(db()) as c,c:
        c.execute("CREATE TABLE IF NOT EXISTS backup_config (guild TEXT PRIMARY KEY, channel TEXT)")
        if channel is not None:
            c.execute("INSERT OR REPLACE INTO backup_config VALUES (?,?)",(str(gid),str(channel)))
        row=c.execute("SELECT channel FROM backup_config WHERE guild=?",(str(gid),)).fetchone()
        return int(row[0]) if row else 0

def verify(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as c:
        if c.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
            raise RuntimeError("Backup integrity check failed")

def write_backup(target):
    fd,name=tempfile.mkstemp(dir=target.parent,prefix=".pending-")
    os.close(fd)
    tmp=Path(name)
    try:
        with closing(db()) as source,closing(sqlite3.connect(tmp)) as dest:
            source.backup(dest)
        verify(tmp)
        os.replace(tmp,target)
    finally:
        tmp.unlink(missing_ok=True)

def write_inventory(target,data):
    fd,name=tempfile.mkstemp(dir=target.parent,prefix=".pending-")
    tmp=Path(name)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(data,f)
        json.loads(tmp.read_text(encoding="utf-8"))
        os.replace(tmp,target)
    finally:tmp.unlink(missing_ok=True)

def prune(root,gid,now):
    cutoff=now.timestamp()-30*86400
    for pattern in (f"guardian-{gid}-*.sqlite",f"inventory-{gid}-*.json"):
        files=sorted(root.glob(pattern),key=lambda p:p.stat().st_mtime,reverse=True)
        for p in files[1:]:
            if p.is_file() and not p.is_symlink() and p.stat().st_mtime<cutoff:p.unlink()

def register(client,tree,guild,owner_only):
    group=app_commands.Group(name="backups",description="Local Guardian backup management")
    lock=asyncio.Lock()
    gid=guild.id
    def safe(c):
        return isinstance(c,discord.TextChannel) and c.category and canonical(c.category.name)==STAFF[0] and private_log(c)
    async def run(g,manual=False):
        now=datetime.now(timezone.utc)
        root=directory()
        day=now.date().isoformat()
        week=now.strftime("%G-W%V")
        target=root/f"guardian-{gid}-{day}.sqlite"
        inventory=root/f"inventory-{gid}-{week}.json"
        if manual or not target.exists():
            await asyncio.to_thread(write_backup,target)
        if manual or not inventory.exists():
            data=snapshot(g,await fetch_channels(g))
            data["roles"]=[{"id":r.id,"name":r.name,"permissions":r.permissions.value,"position":r.position} for r in await g.fetch_roles()]
            await asyncio.to_thread(write_inventory,inventory,data)
        await asyncio.to_thread(prune,root,gid,now)
        return target.name,inventory.name
    @group.command(name="configure",description="Enable local backups and private failure alerts; omit channel to disable")
    async def configure(i:discord.Interaction,confirm:bool,channel:discord.TextChannel=None):
        if not await owner_only(i):return
        if not confirm or (channel and not safe(channel)):
            return await i.response.send_message("Confirm and select an administrator-only staff channel.",ephemeral=True)
        async with lock:config(gid,channel.id if channel else 0)
        await i.response.send_message("Backup schedule enabled." if channel else "Schedule disabled; existing files retained.",ephemeral=True)
    @group.command(name="now",description="Create and verify local database and inventory backups")
    async def now(i:discord.Interaction,confirm:bool):
        if not await owner_only(i):return
        if not confirm:return await i.response.send_message("Confirmation required.",ephemeral=True)
        await i.response.defer(ephemeral=True)
        async with lock:
            names=await run(i.guild,True)
        await i.followup.send("Verified database and inventory written: "+", ".join(names),ephemeral=True)
    @group.command(name="status",description="Show local backup inventory and verify latest database")
    async def status(i:discord.Interaction):
        if not await owner_only(i):return
        await i.response.defer(ephemeral=True)
        async with lock:
            root=directory()
            files=sorted(root.glob(f"guardian-{gid}-*.sqlite"),reverse=True)
            inventories=sorted(root.glob(f"inventory-{gid}-*.json"),reverse=True)
            result="No database backup"
            if files:
                try:
                    await asyncio.to_thread(verify,files[0])
                    result=files[0].name+" — integrity OK"
                except Exception:result="Latest database integrity check failed"
            await i.followup.send(f"Schedule: {'enabled' if config(gid) else 'disabled'}\nDatabase copies: {len(files)}\nInventory copies: {len(inventories)}\n{result}\nSame-volume storage only.",ephemeral=True)
    @group.command(name="inspect",description="Verify a saved database without restoring it")
    async def inspect(i:discord.Interaction,filename:str):
        if not await owner_only(i):return
        await i.response.defer(ephemeral=True)
        async with lock:
            root=directory()
            files={p.name:p for p in root.glob(f"guardian-{gid}-*.sqlite") if p.is_file() and not p.is_symlink()}
            if filename not in files:
                return await i.followup.send("Choose an existing backup: "+", ".join(sorted(files,reverse=True)[:15]),ephemeral=True)
            p=files[filename]
            try:
                await asyncio.to_thread(verify,p)
                result=f"{p.name}: integrity OK; {p.stat().st_size:,} bytes. No live data changed."
            except Exception:
                result="Backup verification failed. Do not restore this copy."
            await i.followup.send(result,ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
    last_alert=None
    @tasks.loop(hours=1)
    async def poll():
        nonlocal last_alert
        async with lock:
            channel=config(gid)
            g=client.get_guild(gid)
            if not channel or not g or g.unavailable:return
            try:
                await run(g)
                last_alert=None
            except Exception:
                logging.exception("Automated backup failed")
                day=datetime.now(timezone.utc).date()
                if last_alert==day:return
                try:
                    c=await g.fetch_channel(channel)
                    if safe(c):
                        await c.send("Guardian local backup failed. Check Railway logs and storage capacity.",allowed_mentions=discord.AllowedMentions.none())
                        last_alert=day
                except Exception:logging.exception("Backup failure notification failed")
    @poll.before_loop
    async def ready():await client.wait_until_ready()
    tree.add_command(group,guild=guild)
    return poll
