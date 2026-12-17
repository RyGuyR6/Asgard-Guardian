"""Owner-approved, non-destructive channel migration with durable snapshots."""
import os
import json
import uuid
import sqlite3
import discord
from layout import LAYOUT, STAFF, canonical, ALIASES
from channel_compat import fetch_channels, channel_snapshot

ARCHIVE = "📜・HELHEIM | LEGACY ARCHIVE"

def db():
    path = os.environ.get("DATABASE_PATH", "/data/guardian.db")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    con = sqlite3.connect(path, timeout=5.0)
    con.execute("PRAGMA busy_timeout=5000")
    con.execute("CREATE TABLE IF NOT EXISTS backups (id TEXT PRIMARY KEY, guild TEXT NOT NULL, payload TEXT NOT NULL)")
    return con

def snapshot(guild, channels):
    return {"channels": [channel_snapshot(c) for c in channels], "roles": [{"id": r.id, "name": r.name,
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
    if len(rows) != len(wanted) or any(c.get("unsupported") or c["type"] not in (0, 2) for c in rows):
        raise ValueError("Only existing text and voice channels are supported.")
    if any(canonical(c["name"]) == "cheater-watch" for c in rows):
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

def comparable_channel(row):
    if row is None:
        return None
    return {**row, "overwrites": sorted(row["overwrites"], key=lambda o: (o["role"], o["id"], o["allow"], o["deny"]))}

def category_inventory(data):
    return sorted([[c["id"], c["name"], c["position"]] for c in data["channels"] if c["type"] == 4], key=lambda c:c[0])

def category_order(channels):
    result = []
    for name in [x[0] for x in LAYOUT]+[STAFF[0]]:
        matches = [c for c in channels if canonical(c.name) == name]
        if len(matches) != 1 or not isinstance(matches[0], discord.CategoryChannel):
            raise ValueError("Missing or ambiguous Viking category: "+name)
        result.append(matches[0])
    return result

def legacy_candidates(data):
    names = {x[0] for x in LAYOUT} | {STAFF[0]}
    protected = {c["id"] for c in data["channels"] if c["type"] == 4 and (canonical(c["name"]) in names or c["name"].startswith(ARCHIVE))}
    planned_names = {n for _, texts, voices in LAYOUT for n in (*texts, *voices)} | set(STAFF[1])
    return [c for c in data["channels"] if c["type"] in (0,2)
            and not c.get("unsupported") and c["parent"] not in protected
            and canonical(c["name"]) not in planned_names and  "cheater" not in canonical(c["name"]).casefold()]

def cleanup_plan(channels):
    cats = category_order(channels)
    def one(matches, label):
        if len(matches)!=1:
            raise ValueError("Missing or ambiguous "+label)
        return matches[0]
    def text_named(name):
        return one([c for c in channels if isinstance(c,discord.TextChannel) and c.name==name],name)
    memes = text_named("memes")
    sentinel = text_named("r6-cheater-watch")
    duplicate = one([c for c in channels if isinstance(c,discord.TextChannel) and canonical(c.name)=="cheater-watch" and c.category_id==cats[5].id],"duplicate Sentinel channel")
    archive = one([c for c in channels if isinstance(c,discord.CategoryChannel) and c.name.startswith(ARCHIVE)],"legacy archive")
    if archive.overwrites_for(archive.guild.default_role).view_channel is not False:
        raise ValueError("Archive is not private.")
    rows = [[duplicate.id,duplicate.name,"legacy-unused-cheater-watch",archive.id,True],
            [memes.id,memes.name,ALIASES["memes"],cats[1].id,False],
            [sentinel.id,sentinel.name,ALIASES["cheater-watch"],cats[5].id,False]]
    for cid,old,new,parent,private in rows:
        if any(c.id!=cid and c.id!=duplicate.id and c.name==new for c in channels):
            raise ValueError("Name collision: "+new)
    return rows

def register(server, owner_only, lock):
    async def reply(i, message):
        await i.followup.send(message[:1900], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @server.command(name="reorder-preview", description="Preview Viking category order")
    async def reorder_preview(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        async with lock:
            channels = await fetch_channels(i.guild)
            ordered = category_order(channels)
            data = snapshot(i.guild, channels)
            data["reorder"] = [c.id for c in ordered]
            data["category_inventory"] = category_inventory(data)
            key = save(i.guild, data)
            await reply(i, "Order plan: "+key+"\n"+"\n".join(c.name for c in ordered))

    @server.command(name="reorder", description="Move approved Viking categories above legacy categories")
    async def reorder(i: discord.Interaction, backup_id: str, confirm: bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            data = load(i.guild, backup_id)
            channels = await fetch_channels(i.guild)
            ordered = category_order(channels)
            current = snapshot(i.guild, channels)
            if data.get("reorder") != [c.id for c in ordered] or data.get("category_inventory") != category_inventory(current):
                await reply(i, "Inventory changed or invalid plan. Run reorder-preview again.")
                return
            # Reverse insertion at position zero preserves the requested order.
            for c in reversed(ordered):
                await c.edit(position=0, reason="Approved Viking category order")
            await reply(i, "Category reorder requested. No channels deleted or reparented. Verify sidebar order.")

    @server.command(name="legacy-preview", description="Preview legacy text and voice channels for archive")
    async def legacy_preview(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        async with lock:
            channels = await fetch_channels(i.guild)
            data = snapshot(i.guild, channels)
            rows = legacy_candidates(data)
            if not rows:
                await reply(i, "No eligible legacy channels.")
                return
            rows = rows[:25]
            data["selection"] = [r["id"] for r in rows]
            key = save(i.guild, data)
            lines = [r["name"][:40]+" ("+str(r["id"])+")" for r in rows]
            await reply(i, "Archive plan "+key+" (up to 25 per batch; review every channel)\n"+"\n".join(lines)+"\nAdministrators retain access. Original categories remain.")

    @server.command(name="cleanup-preview", description="Preview original memes and Sentinel channel migration")
    async def cleanup_preview(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        async with lock:
            channels = await fetch_channels(i.guild)
            rows = cleanup_plan(channels)
            data = snapshot(i.guild, channels)
            data["cleanup"] = rows
            key = save(i.guild, data)
            await reply(i, "Cleanup plan: "+key+"\n"+"\n".join(str(cid)+" "+old+" → "+new+" (destination "+str(parent)+")" for cid,old,new,parent,private in rows))

    @server.command(name="cleanup", description="Apply approved original channel migration")
    async def cleanup(i: discord.Interaction, backup_id: str, confirm: bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            data = load(i.guild, backup_id)
            channels = await fetch_channels(i.guild)
            rows = cleanup_plan(channels)
            current = snapshot(i.guild, channels)
            before = {r["id"]:comparable_channel(r) for r in data["channels"]}
            after = {r["id"]:comparable_channel(r) for r in current["channels"]}
            if data.get("cleanup") != rows or any(before.get(cid)!=after.get(cid) for cid in {x for row in rows for x in (row[0],row[3])}):
                await reply(i, "Plan changed; preview again.")
                return
            by_id = {c.id:c for c in channels}
            for cid,old,new,parent,private in rows:
                await by_id[cid].edit(name=new, category=by_id[parent], sync_permissions=private, reason="Approved legacy cleanup")
            await reply(i, "Cleanup completed. Original channel IDs retained. Backup: "+backup_id+"; test Sentinel now.")

    @server.command(name="backup", description="Save current channel and role configuration")
    async def backup(i: discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        async with lock:
            key = save(i.guild, snapshot(i.guild, await fetch_channels(i.guild)))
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
                data = snapshot(i.guild, await fetch_channels(i.guild))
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
            channels={c.id:c for c in await fetch_channels(i.guild)}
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
                channels = await fetch_channels(i.guild)
                current = snapshot(i.guild, channels)
                by_id = {r["id"]:r for r in current["channels"]}
                changed = [r["name"] for r in rows if comparable_channel(by_id.get(r["id"])) != comparable_channel(r)]
                if changed:
                    raise ValueError("Layout changed since preview for: "+", ".join(changed)+". Create a new preview.")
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
                channels = {c.id:c for c in await fetch_channels(i.guild)}
                prepared = []
                for row in rows:
                    c = channels.get(row["id"])
                    parent = channels.get(row["parent"])
                    if not isinstance(c, (discord.TextChannel, discord.VoiceChannel)) or (row["parent"] is not None and not isinstance(parent,discord.CategoryChannel)):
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
