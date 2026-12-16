"""Additive layout updates with state-bound approval and persistent history."""
import hashlib
import json
import os
import discord
from channel_compat import fetch_channels, channel_snapshot
from discord import app_commands
from archive import db,save,snapshot
from layout import LAYOUT,STAFF, canonical
from staff import overwrites
from members import private_log

def plan(channels):
    actions=[]
    conflicts=[]
    for name,texts,voices,private in [(*x,False) for x in LAYOUT]+[(STAFF[0],STAFF[1],(),True)]:
        cats=[c for c in channels if canonical(c.name)==name]
        if len(cats)>1 or (cats and (not isinstance(cats[0],discord.CategoryChannel) or (private and not private_log(cats[0])))):
            conflicts.append(name)
            continue
        cat=cats[0] if cats else None
        if not cat:actions.append((name,None,"category",private))
        for names,kind,cls in [(texts,"text",discord.TextChannel),(voices,"voice",discord.VoiceChannel)]:
            for n in names:
                matches=[c for c in channels if canonical(c.name)==n]
                if not matches:actions.append((name,n,kind,private))
                elif len(matches)!=1 or not cat or not isinstance(matches[0],cls) or matches[0].category_id!=cat.id:
                    conflicts.append(n)
    return actions,conflicts

def code(guild,actions,conflicts,inventory):
    return hashlib.sha256(json.dumps([guild,actions,conflicts,inventory],sort_keys=True).encode()).hexdigest()[:16]

def history(guild,entry=None):
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS layout_history (guild TEXT, stamp TEXT DEFAULT CURRENT_TIMESTAMP, detail TEXT)")
        if entry is not None:c.execute("INSERT INTO layout_history(guild,detail) VALUES (?,?)",(str(guild),entry))
        return c.execute("SELECT stamp,detail FROM layout_history WHERE guild=? ORDER BY rowid DESC LIMIT 10",(str(guild),)).fetchall()

def register(tree,guild,owner_only,lock):
    group=app_commands.Group(name="update",description="Incremental additive server updates")
    async def inspect(g):
        channels=await fetch_channels(g)
        actions,conflicts=plan(channels)
        inventory=sorted(snapshot(g,channels)["channels"],key=lambda r:r["id"])
        return channels,actions,conflicts,code(g.id,actions,conflicts,inventory)
    @group.command(name="preview",description="Preview missing layout items and conflicts")
    async def preview(i:discord.Interaction):
        if not await owner_only(i):return
        await i.response.defer(ephemeral=True)
        _,actions,conflicts,key=await inspect(i.guild)
        msg="Create: "+", ".join(n or cat for cat,n,_,_ in actions)+"\nConflicts (skipped): "+", ".join(conflicts)
        await i.followup.send(msg[:1750]+"\nApproval code: "+key,ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
    @group.command(name="apply",description="Apply approved missing layout items only")
    async def apply(i:discord.Interaction,approval_code:str,confirm:bool):
        if not await owner_only(i):return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            created=[]
            backup=None
            try:
                channels,actions,conflicts,key=await inspect(i.guild)
                if key!=approval_code:raise ValueError("Layout changed; run preview again.")
                if not actions:
                    await i.followup.send("No missing layout items to create.",ephemeral=True)
                    return
                backup=save(i.guild,snapshot(i.guild,channels))
                history(i.guild_id,"Started update; backup "+backup)
                cats={canonical(c.name):c for c in channels if isinstance(c,discord.CategoryChannel)}
                for cat,n,kind,private in actions:
                    kwargs={"overwrites":overwrites(i.guild)} if private else {}
                    if kind=="category":
                        cats[cat]=await i.guild.create_category(cat,reason="Approved incremental update",**kwargs)
                    else:
                        factory=cats[cat].create_text_channel if kind=="text" else cats[cat].create_voice_channel
                        await factory(n,reason="Approved incremental update",**kwargs)
                    created.append(n or cat)
                detail=f"Created {len(created)} items; backup {backup}; skipped {len(conflicts)} conflicts."
                history(i.guild_id,detail)
                await i.followup.send(detail,ephemeral=True)
            except (ValueError,discord.HTTPException) as exc:
                detail=f"Stopped after {len(created)} creations; backup {backup}: {exc}"
                history(i.guild_id,detail)
                await i.followup.send(detail[:1900],ephemeral=True)
    @group.command(name="history",description="View recent incremental update attempts")
    async def recent(i:discord.Interaction):
        if not await owner_only(i):return
        await i.response.send_message(("\n".join(f"{stamp}: {detail}" for stamp,detail in history(i.guild_id)) or "No updates recorded.")[:1900],ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
    @tree.command(name="version",guild=guild,description="Show deployed revision")
    async def version(i:discord.Interaction):
        await i.response.send_message("Guardian revision: "+os.getenv("RAILWAY_GIT_COMMIT_SHA","unknown (local deployment)"),ephemeral=True)
    tree.add_command(group,guild=guild)
