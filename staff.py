"""Conservative owner-approved staff category provisioning."""
import discord
from channel_compat import fetch_channels, channel_snapshot
from discord import app_commands
from layout import STAFF, canonical

def overwrites(guild):
    if guild.me is None:
        raise ValueError("Guardian member unavailable.")
    return {guild.default_role:discord.PermissionOverwrite(view_channel=False),
            guild.me:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,manage_channels=True)}

def restricted(channel):
    from members import private_log
    return private_log(channel)

def register(tree,guild,owner_only,lock):
    group=app_commands.Group(name="staff",description="Private staff area setup")

    @group.command(name="preview",description="Preview private staff area")
    async def preview(i:discord.Interaction):
        if not await owner_only(i): return
        await i.response.send_message(STAFF[0]+"\n"+"\n".join(STAFF[1])+"\nOwner, administrators and Guardian only initially. No role grants or existing channel changes.",ephemeral=True)

    @group.command(name="apply",description="Create missing restricted staff channels")
    async def apply(i:discord.Interaction,confirm:bool):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            created=[]
            try:
                channels=await fetch_channels(i.guild)
                matches=[c for c in channels if canonical(c.name)==STAFF[0]]
                if len(matches)>1 or (matches and (not isinstance(matches[0],discord.CategoryChannel) or not restricted(matches[0]))):
                    raise ValueError("Existing staff category ambiguous or not restricted.")
                category=matches[0] if matches else await i.guild.create_category(STAFF[0],overwrites=overwrites(i.guild),reason="Owner-approved private staff area")
                if not matches: created.append(category.name)
                for name in STAFF[1]:
                    existing=[c for c in channels if canonical(c.name)==name]
                    if existing:
                        if len(existing)!=1 or not isinstance(existing[0],discord.TextChannel) or existing[0].category_id!=category.id or not restricted(existing[0]):
                            raise ValueError("Existing channel conflict: "+name)
                        continue
                    await category.create_text_channel(name,overwrites=overwrites(i.guild),reason="Owner-approved private staff area")
                    created.append(name)
                await i.followup.send("Created: "+(", ".join(created) or "none")+". Existing channels unchanged. Administrators bypass channel restrictions.",ephemeral=True)
            except (ValueError,discord.HTTPException) as exc:
                await i.followup.send("Stopped: "+str(exc)+"\nCreated before stop: "+(", ".join(created) or "none"),ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
    tree.add_command(group,guild=guild)
