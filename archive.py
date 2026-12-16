"""Owner-approved, non-destructive channel migration with durable snapshots."""
import os
import json
import uuid
import sqlite3
import discord

ARCHIVE = "📜・HELHEIM | LEGACY ARCHIVE"

def db():
    path = os.environ.get("DATABASE_PATH", "/data/guardian.db")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS backups (id TEXT PRIMARY KEY, guild TEXT NOT NULL, payload TEXT NOT NULL)")
    return con

def snapshot(guild, channels):
    return {"channels": [{
        "id": c.id, "name": c.name, "type": c.type.value,
        "parent": getattr(c, "category_id", None), "position": c.position,
        "synced": getattr(c, "permissions_synced", False),
        "overwrites": [{"id": t.id, "role": isinstance(t, discord.Role),
                        "allow": o.pair()[0].value, "deny": o.pair()[1].value}
                       for t, o in c.overwrites.items()]
    } for c in channels], "roles": [{"id": r.id, "name": r.name,
        "permissions": r.permissions.value, "position": r.position} for r in guild.roles]}

def save(guild, payload):
    key = uuid.uuid4().hex[:12]
    with db() as con:
        con.execute("INSERT INTO backups VALUES (?,?,?)", (key, str(guild.id), json.dumps(payload)))
    return key

def load(guild, key):
    with db() as con:
        row = con.execute("SELECT payload FROM backups WHERE id=? AND guild=?", (key, str(guild.id))).fetchone()
    if not row:
        raise ValueError("Backup not found.")
    return json.loads(row[0])

def migration_status(guild,key,phase=None):
    with db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS migration_status (guild TEXT, backup TEXT, phase TEXT, PRIMARY KEY(guild,backup))")
        if phase is not None:
            con.execute("INSERT OR REPLACE INTO migration_status VALUES (?,?,?)",(str(guild),key,phase))
        row=con.execute("SELECT phase FROM migration_status WHERE guild=? AND backup=?",(str(guild),key)).fetchone()
    return row[0] if row else "not started"

def selected(payload, ids):
    wanted = {int(x.strip()) for x in ids.split(",") if x.strip()}
    if not wanted or len(wanted) > 50:
        raise ValueError("Select 1–50 channel IDs.")
    rows = [c for c in payload["channels"] if c["id"] in wanted]
    if len(rows) != len(wanted) or any(c["type"] not in (0, 2) for c in rows):
        raise ValueError("Only existing text and voice channels are supported.")
    if any(c["name"] == "cheater-watch" for c in rows):
        raise ValueError("Sentinel channel is protected.")
    return rows

def private_overwrites(guild):
    return {guild.default_role: discord.PermissionOverwrite(view_channel=False),
            guild.me: discord.PermissionOverwrite(view_channel=True, manage_channels=True, manage_roles=True)}

async def original_overwrites(guild, row):
    result = {}
    for item in row["overwrites"]:
        target = guild.get_role(item["id"]) if item["role"] else guild.get_member(item["id"])
        if target is None and not item["role"]:
            target = await guild.fetch_member(item["id"])
        if target is None:
            raise ValueError("Original overwrite target missing; restore stopped.")
        result[target] = discord.PermissionOverwrite.from_pair(discord.Permissions(item["allow"]), discord.Permissions(item["deny"]))
    return result

def register(server, owner_only, lock):
    async def reply(i, message):
        await i.followup.send(message[:1900], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @server.command(name="backup", description="Save current channel and role configuration")
    async def backup(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        async with lock:
            key = save(i.guild, snapshot(i.guild, await i.guild.fetch_channels()))
        await reply(i, "Backup ID: "+key+" (configuration only; messages remain in Discord).")

    @server.command(name="backups", description="List saved configuration backups")
    async def backups(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        with db() as con:
            rows = con.execute("SELECT id FROM backups WHERE guild=? ORDER BY rowid DESC LIMIT 20", (str(i.guild.id),)).fetchall()
        await reply(i, "\n".join(r[0] for r in rows) or "No backups.")

    @server.command(name="archive-preview", description="Select legacy text or voice channels by comma-separated IDs")
    async def archive_preview(i: discord.Interaction, channel_ids: str):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        async with lock:
            try:
                data = snapshot(i.guild, await i.guild.fetch_channels())
                rows = selected(data, channel_ids)
                data["selection"] = [r["id"] for r in rows]
                key = save(i.guild, data)
                await reply(i, "Archive plan "+key+"\n"+"\n".join(r["name"]+" ("+str(r["id"])+")" for r in rows)+"\nOriginal categories retained. Administrators can still see archived channels.")
            except ValueError as e:
                await reply(i, str(e))

    @server.command(name="migration-status", description="Inspect migration progress and current channel locations")
    async def status(i: discord.Interaction, backup_id: str):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        try:
            data=load(i.guild,backup_id)
            rows=selected(data,",".join(map(str,data.get("selection",[]))))
            channels={c.id:c for c in await i.guild.fetch_channels()}
            lines=[]
            for row in rows:
                c=channels.get(row["id"])
                lines.append(row["name"]+": "+("missing" if c is None else str(c.category_id)))
            await reply(i,"Phase: "+migration_status(i.guild_id,backup_id)+"\n"+"\n".join(lines))
        except (ValueError,discord.HTTPException) as e:
            await reply(i,str(e))

    @server.command(name="archive", description="Apply saved archive plan without deleting channels")
    async def archive(i: discord.Interaction, backup_id: str, confirm: bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            try:
                data = load(i.guild, backup_id)
                rows = selected(data, ",".join(map(str,data.get("selection",[]))))
                channels = await i.guild.fetch_channels()
                current = snapshot(i.guild, channels)
                by_id = {r["id"]:r for r in current["channels"]}
                if any(by_id.get(r["id"]) != r for r in rows):
                    raise ValueError("Layout changed since preview. Create a new preview or restore the original plan.")
                if migration_status(i.guild_id,backup_id) != "not started":
                    raise ValueError("Plan already attempted; inspect status and restore before making a new plan.")
                migration_status(i.guild_id,backup_id,"archive started")
                category = await i.guild.create_category(ARCHIVE+" "+backup_id, overwrites=private_overwrites(i.guild), reason="Owner-approved archive")
                for row in rows:
                    channel = next(c for c in channels if c.id == row["id"])
                    await channel.edit(category=category, sync_permissions=True, reason="Owner-approved archive")
                migration_status(i.guild_id,backup_id,"archive completed")
                await reply(i, "Archived "+str(len(rows))+" channels. Restore using "+backup_id)
            except (ValueError, discord.HTTPException) as e:
                await reply(i, "Stopped: "+str(e)+". If partial, use restore-preview with the original backup ID.")

    @server.command(name="restore-preview", description="Preview restoration of selected original channels")
    async def restore_preview(i: discord.Interaction, backup_id: str):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        try:
            data = load(i.guild, backup_id)
            rows = selected(data, ",".join(map(str,data.get("selection",[]))))
            await reply(i, "Restore "+backup_id+"\n"+"\n".join(r["name"]+" → "+str(r["parent"]) for r in rows)+"\nNew channels and categories are not deleted.")
        except ValueError as e:
            await reply(i,str(e))

    @server.command(name="restore", description="Restore archived channel parents and original overwrites")
    async def restore(i: discord.Interaction, backup_id: str, confirm: bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            try:
                data = load(i.guild, backup_id)
                rows = selected(data, ",".join(map(str,data.get("selection",[]))))
                channels = {c.id:c for c in await i.guild.fetch_channels()}
                prepared = []
                for row in rows:
                    c = channels.get(row["id"])
                    parent = channels.get(row["parent"])
                    if c is None or (row["parent"] is not None and not isinstance(parent,discord.CategoryChannel)):
                        raise ValueError("Original channel or category missing.")
                    prepared.append((c,parent,row,await original_overwrites(i.guild,row)))
                recovery_id=save(i.guild,snapshot(i.guild,list(channels.values())))
                migration_status(i.guild_id,backup_id,"restore started")
                for c,parent,row,overwrites in prepared:
                    await c.edit(category=parent, sync_permissions=False, overwrites=overwrites, reason="Owner-approved restore")
                for c,parent,row,overwrites in sorted(prepared,key=lambda x:x[2]["position"]):
                    await c.edit(position=row["position"], reason="Restore channel order")
                migration_status(i.guild_id,backup_id,"restore completed")
                await reply(i,"Restored selected channels and original overwrites. Empty archive and new layout remain. Pre-restore configuration snapshot: "+recovery_id)
            except (ValueError,discord.HTTPException) as e:
                await reply(i,"Restore stopped: "+str(e)+". Backup retained; review and retry.")
