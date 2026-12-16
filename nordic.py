import discord
from discord import app_commands
from layout import LAYOUT, STAFF, ALIASES, canonical
from archive import save, load, snapshot
from channel_compat import fetch_channels

def plan(channels):
    result=[]
    for cat,texts,voices in (*LAYOUT, (*STAFF, ())):
        matches=[c for c in channels if canonical(c.name)==cat]
        if len(matches)!=1 or not isinstance(matches[0],discord.CategoryChannel):
            raise ValueError("Missing or ambiguous category: "+cat)
        parent=matches[0]
        for c in [parent]+[c for c in channels if c.category_id==parent.id and canonical(c.name) in (*texts,*voices) and isinstance(c,(discord.TextChannel,discord.VoiceChannel))]:
            target=ALIASES[canonical(c.name)]
            if c.name!=target:
                if any(x.id!=c.id and x.name==target for x in channels):
                    raise ValueError("Name collision: "+target)
                result.append([c.id,c.name,target])
    return result

def register(tree,guild,owner_only,lock):
    group=app_commands.Group(name="theme",description="Nordic channel typography")
    @group.command(name="preview",description="Preview Nordic renames in existing Viking categories")
    async def preview(i:discord.Interaction):
        if not await owner_only(i):return
        await i.response.defer(ephemeral=True)
        async with lock:
            channels=await fetch_channels(i.guild)
            rows=plan(channels)
            data=snapshot(i.guild,channels)
            data["theme"]=rows
            key=save(i.guild,data)
            await i.followup.send("Theme plan: "+key+" | "+str(len(rows))+" renames\n"+"\n".join(a+" → "+b for _,a,b in rows)[:1750],ephemeral=True)
    @group.command(name="apply",description="Apply approved Nordic renames")
    async def apply(i:discord.Interaction,backup_id:str,confirm:bool):
        if not await owner_only(i):return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            channels=await fetch_channels(i.guild)
            rows=plan(channels)
            if load(i.guild,backup_id).get("theme")!=rows:
                await i.followup.send("Plan changed; preview again.",ephemeral=True)
                return
            by_id={c.id:c for c in channels}
            for cid,old,new in rows:
                await by_id[cid].edit(name=new,reason="Approved Nordic theme")
            await i.followup.send("Renamed "+str(len(rows))+" items. Restore plan: "+backup_id,ephemeral=True)
    @group.command(name="restore",description="Restore original names from a theme plan")
    async def restore(i:discord.Interaction,backup_id:str,confirm:bool):
        if not await owner_only(i):return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            rows=load(i.guild,backup_id).get("theme")
            channels=await fetch_channels(i.guild)
            by_id={c.id:c for c in channels}
            if rows is None or any(cid not in by_id or by_id[cid].name not in (old,new) or any(c.id!=cid and c.name==old for c in channels) for cid,old,new in rows):
                await i.followup.send("Missing channel, changed name or collision; stopped.",ephemeral=True)
                return
            for cid,old,new in rows:
                if by_id[cid].name==new:
                    await by_id[cid].edit(name=old,reason="Restore original theme")
            await i.followup.send("Original names restored.",ephemeral=True)
    tree.add_command(group,guild=guild)
