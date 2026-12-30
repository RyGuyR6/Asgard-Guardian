"""Opt-in persistent temporary voice rooms."""
import asyncio
import logging
from contextlib import closing
import discord
from discord import app_commands
from discord.ext import tasks
from archive import db
from layout import canonical, small

LONGHOUSE = "🔱・THE LONGHOUSE | VOICE"
PANEL_IDS = frozenset(f"guardian:room:{name}" for name in ("rename", "limit", "transfer", "info"))

def store(sql, args=()):
    with closing(db()) as con, con:
        con.execute("CREATE TABLE IF NOT EXISTS voice_config (guild TEXT PRIMARY KEY, lobby TEXT NOT NULL)")
        con.execute("CREATE TABLE IF NOT EXISTS voice_rooms (guild TEXT, channel TEXT PRIMARY KEY, owner TEXT NOT NULL, category TEXT NOT NULL)")
        return con.execute(sql,args).fetchall()

async def create_temporary_room(member, lobby):
    """Create at the guild's current maximum permitted voice bitrate."""
    return await member.guild.create_voice_channel(
        name=f"{member.display_name[:70]} • Room",
        category=lobby.category,
        overwrites=lobby.overwrites,
        bitrate=int(member.guild.bitrate_limit),
        reason="Guardian temporary room",
    )

def register(client, tree, guild, owner_only):
    group = app_commands.Group(name="room",description="Longhouse temporary voice rooms")
    lock = asyncio.Lock()
    gid = str(guild.id)
    # A configured panel is bound to the exact persisted guild/channel/message.
    # Read once on startup, so component acknowledgement never blocks on SQLite.
    panel_binding = None

    def rooms():
        return store("SELECT channel,owner,category FROM voice_rooms WHERE guild=?",(gid,))

    def lobby_id():
        rows = store("SELECT lobby FROM voice_config WHERE guild=?",(gid,))
        return int(rows[0][0]) if rows else None

    @group.command(name="configure",description="Enable a dedicated Join to Create voice channel")
    async def configure(i:discord.Interaction, lobby:discord.VoiceChannel, confirm:bool):
        if not await owner_only(i): return
        if not confirm or not lobby.category or canonical(lobby.category.name)!=LONGHOUSE or lobby.name.casefold() not in ("join to create",small("Join to Create")):
            return await i.response.send_message("Create a voice channel named Join to Create in The Longhouse, then confirm.",ephemeral=True)
        if any(int(row[0])==lobby.id for row in rooms()):
            return await i.response.send_message("A temporary room cannot be the lobby.",ephemeral=True)
        async with lock:
            store("INSERT OR REPLACE INTO voice_config VALUES (?,?)",(gid,str(lobby.id)))
        await i.response.send_message("Join to Create enabled.",ephemeral=True)

    @group.command(name="disable",description="Disable new temporary rooms")
    async def disable(i:discord.Interaction, confirm:bool):
        if not await owner_only(i): return
        if not confirm: return await i.response.send_message("Confirmation required.",ephemeral=True)
        async with lock:
            store("DELETE FROM voice_config WHERE guild=?",(gid,))
        await i.response.send_message("Creation disabled. Existing temporary rooms still clean up when empty.",ephemeral=True)

    async def cleanup(g):
        for cid,owner,category in rooms():
            c=g.get_channel(int(cid))
            if c is None:
                try: c=await g.fetch_channel(int(cid))
                except discord.NotFound:
                    store("DELETE FROM voice_rooms WHERE guild=? AND channel=?",(gid,cid))
                    continue
                except discord.HTTPException: continue
            if not isinstance(c,discord.VoiceChannel) or c.category_id!=int(category) or not c.category or canonical(c.category.name)!=LONGHOUSE or c.id==lobby_id():
                continue
            if not c.members:
                try: await c.delete(reason="Guardian empty temporary room")
                except discord.NotFound: pass
                except discord.HTTPException: continue
                store("DELETE FROM voice_rooms WHERE guild=? AND channel=?",(gid,cid))

    @tasks.loop(seconds=60)
    async def sweep():
        g=client.get_guild(guild.id)
        if not g or g.unavailable: return
        async with lock:
            try: await cleanup(g)
            except Exception: logging.exception("Temporary room cleanup failed")

    @sweep.before_loop
    async def ready():
        await client.wait_until_ready()

    async def voice(member,before,after):
        if member.bot or member.guild.id!=guild.id or before.channel==after.channel: return
        async with lock:
            lobby=after.channel
            if not lobby or lobby.id!=lobby_id() or not isinstance(lobby,discord.VoiceChannel): return
            if not lobby.category or canonical(lobby.category.name)!=LONGHOUSE: return
            if not member.voice or member.voice.channel!=lobby: return
            existing=next((member.guild.get_channel(int(cid)) for cid,owner,cat in rooms() if owner==str(member.id)),None)
            if existing and isinstance(existing,discord.VoiceChannel) and existing.category_id==lobby.category_id:
                try: await member.move_to(existing,reason="Guardian existing room")
                except discord.HTTPException: pass
                return
            if len(rooms())>=25: return
            # Copy lobby restrictions rather than granting new access.
            try:
                c=await create_temporary_room(member,lobby)
                store("INSERT INTO voice_rooms VALUES (?,?,?,?)",(gid,str(c.id),str(member.id),str(lobby.category_id)))
                if member.voice and member.voice.channel==lobby:
                    await member.move_to(c,reason="Guardian temporary room")
            except Exception: logging.exception("Temporary room creation or move failed")

    async def owned(i):
        if i.guild_id!=guild.id or not isinstance(i.user,discord.Member) or not i.user.voice:
            return None
        c=i.user.voice.channel
        if not isinstance(c,discord.VoiceChannel) or not c.category or canonical(c.category.name)!=LONGHOUSE or c.id==lobby_id(): return None
        return c if any(cid==str(c.id) and owner==str(i.user.id) and cat==str(c.category_id) for cid,owner,cat in rooms()) else None

    @group.command(name="rename",description="Rename your temporary room")
    async def rename(i:discord.Interaction,name:app_commands.Range[str,1,80]):
        await i.response.defer(ephemeral=True)
        async with lock:
            c=await owned(i)
            if not c: return await i.followup.send("Join your own temporary room first.",ephemeral=True)
            await c.edit(name=name,reason="Guardian room owner rename")
        await i.followup.send("Room renamed.",ephemeral=True)

    @group.command(name="limit",description="Set your room capacity; zero means unlimited")
    async def limit(i:discord.Interaction,players:app_commands.Range[int,0,99]):
        await i.response.defer(ephemeral=True)
        async with lock:
            c=await owned(i)
            if not c: return await i.followup.send("Join your own temporary room first.",ephemeral=True)
            await c.edit(user_limit=players,reason="Guardian room owner capacity")
        await i.followup.send("Room capacity updated.",ephemeral=True)

    class RoomInput(discord.ui.Modal):
        def __init__(self, action, channel_id):
            super().__init__(title=action,timeout=120)
            self.action=action
            self.channel_id=channel_id
            self.value=discord.ui.TextInput(label={"Rename room":"Room name","Player limit":"0–99 (0 = unlimited)","Transfer owner":"New owner Discord user ID"}[action],max_length=80 if action=="Rename room" else 20)
            self.add_item(self.value)

        async def on_submit(self,i):
            await i.response.defer(ephemeral=True)
            try:
                async with lock:
                    c=await owned(i)
                    if not c or c.id!=self.channel_id:
                        return await i.followup.send("Room ownership changed or you left the room.",ephemeral=True)
                    value=self.value.value.strip()
                    if self.action=="Rename room":
                        if not value: return await i.followup.send("Enter a room name.",ephemeral=True)
                        await c.edit(name=value,reason="Guardian room owner rename")
                    elif self.action=="Player limit":
                        if not value.isascii() or not value.isdecimal() or not 0<=int(value)<=99:
                            return await i.followup.send("Enter a number from 0 to 99.",ephemeral=True)
                        await c.edit(user_limit=int(value),reason="Guardian room owner capacity")
                    else:
                        target=next((m for m in c.members if str(m.id)==value and not m.bot and m.id!=i.user.id),None)
                        if not target or any(owner==value for cid,owner,cat in rooms()):
                            return await i.followup.send("Choose another member in your room who does not already own a room.",ephemeral=True)
                        store("UPDATE voice_rooms SET owner=? WHERE guild=? AND channel=? AND owner=?",(value,gid,str(c.id),str(i.user.id)))
                await i.followup.send("Room updated.",ephemeral=True)
            except Exception:
                logging.exception("Voice control modal submit failed: action=%s user=%s guild=%s",self.action,i.user.id,i.guild_id)
                try:
                    await i.followup.send("Guardian couldn't update this room. Please try again; the error was logged.",ephemeral=True)
                except discord.HTTPException:
                    logging.exception("Could not send voice control modal error")

    class Panel(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=None)

        def install_persistent(self):
            nonlocal panel_binding
            try:
                store("CREATE TABLE IF NOT EXISTS voice_panel (guild TEXT PRIMARY KEY, channel TEXT, message TEXT)")
                rows=store("SELECT channel,message FROM voice_panel WHERE guild=?",(gid,))
                if not rows:
                    logging.warning("Voice control panel not configured; use /room panel in its Longhouse channel")
                    return False
                channel_id,message_id=map(int,rows[0])
                if channel_id<=0 or message_id<=0 or not self.is_persistent() or {item.custom_id for item in self.children}!=PANEL_IDS:
                    raise ValueError("Invalid stored voice panel registration")
                panel_binding=(channel_id,message_id)
                client.add_view(self,message_id=message_id)
                logging.info("Registered persistent voice control panel: guild=%s controls=%s",guild.id,len(PANEL_IDS))
                return True
            except Exception:
                panel_binding=None
                logging.exception("Voice control panel registration failed; use /room panel to recover")
                return False

        def matches_panel(self,i):
            message=getattr(i,"message",None)
            author=getattr(message,"author",None)
            return bool(panel_binding and i.guild_id==guild.id and message is not None and
                        (i.channel_id,message.id)==panel_binding and client.user is not None and
                        getattr(author,"id",None)==client.user.id)

        async def interaction_check(self,i):
            if self.matches_panel(i): return True
            if not i.response.is_done():
                await i.response.send_message("This voice control panel is no longer current. Ask an administrator to refresh it with /room panel.",ephemeral=True)
            return False

        async def log_component(self,i):
            if i.guild_id!=guild.id or i.type!=discord.InteractionType.component:return
            custom_id=(i.data or {}).get("custom_id")
            # Only allow-listed IDs can enter logs; do not emit raw non-room IDs,
            # message content, payloads, tokens, or members' private information.
            if isinstance(custom_id,str) and custom_id in PANEL_IDS:
                logging.info("Voice control dispatch: action=%s bound_panel=%s",custom_id.rsplit(":",1)[-1],self.matches_panel(i))
            elif isinstance(custom_id,str) and custom_id.startswith("guardian:room:"):
                logging.warning("Voice control dispatch received an unrecognized room action")

        async def modal(self,i,action):
            # Modal interactions must receive their initial response immediately;
            # defer is not allowed before send_modal. Avoid database reads here.
            logging.info("Voice control button received: action=%s user=%s guild=%s",action,i.user.id,i.guild_id)
            try:
                if i.guild_id!=guild.id or not isinstance(i.user,discord.Member) or not i.user.voice:
                    return await i.response.send_message("Join your own temporary room first.",ephemeral=True)
                c=i.user.voice.channel
                if not isinstance(c,discord.VoiceChannel) or not c.category or canonical(c.category.name)!=LONGHOUSE or c.name.casefold() in ("join to create",small("Join to Create")):
                    return await i.response.send_message("Join your own temporary room first.",ephemeral=True)
                # Ownership is checked after the modal is submitted, after deferring.
                await i.response.send_modal(RoomInput(action,c.id))
            except Exception:
                logging.exception("Voice control button failed: action=%s user=%s guild=%s",action,i.user.id,i.guild_id)
                if not i.response.is_done():
                    try:
                        await i.response.send_message("Guardian couldn't open this control. Please try again; the error was logged.",ephemeral=True)
                    except discord.HTTPException:
                        logging.exception("Could not acknowledge failed voice control button")

        @discord.ui.button(label="Rename Room",emoji="✏️",custom_id="guardian:room:rename",style=discord.ButtonStyle.primary)
        async def rename_button(self,i,button):
            await self.modal(i,"Rename room")

        @discord.ui.button(label="Player Limit",emoji="👥",custom_id="guardian:room:limit",style=discord.ButtonStyle.primary)
        async def limit_button(self,i,button):
            await self.modal(i,"Player limit")

        @discord.ui.button(label="Transfer Owner",emoji="👑",custom_id="guardian:room:transfer")
        async def transfer_button(self,i,button):
            await self.modal(i,"Transfer owner")

        @discord.ui.button(label="Room Info",emoji="ℹ️",custom_id="guardian:room:info")
        async def info_button(self,i,button):
            logging.info("Voice room info button received: user=%s guild=%s",i.user.id,i.guild_id)
            try:
                # Acknowledge before checking room ownership in SQLite.
                await i.response.defer(ephemeral=True)
                c=await owned(i)
                if not c:
                    return await i.followup.send("Join your own temporary room first.",ephemeral=True)
                await i.followup.send(f"Room: {c.name} | Members: {len(c.members)} | Limit: {c.user_limit or 'Unlimited'} | Bitrate: {c.bitrate // 1000} kbps",ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
            except Exception:
                logging.exception("Voice room info button failed: user=%s guild=%s",i.user.id,i.guild_id)
                if i.response.is_done():
                    try:
                        await i.followup.send("Guardian couldn't load room info. Please try again; the error was logged.",ephemeral=True)
                    except discord.HTTPException:
                        logging.exception("Could not send voice room info error")
                else:
                    try:
                        await i.response.send_message("Guardian couldn't load room info. Please try again; the error was logged.",ephemeral=True)
                    except discord.HTTPException:
                        logging.exception("Could not acknowledge failed voice room info button")

    @group.command(name="panel",description="Publish or update the persistent voice control panel")
    async def panel(i:discord.Interaction,channel:discord.TextChannel,confirm:bool):
        nonlocal panel_binding
        if not await owner_only(i): return
        if not confirm or not channel.category or canonical(channel.category.name)!=LONGHOUSE:
            return await i.response.send_message("Confirm a text channel in The Longhouse.",ephemeral=True)
        await i.response.defer(ephemeral=True)
        async with lock:
            store("CREATE TABLE IF NOT EXISTS voice_panel (guild TEXT PRIMARY KEY, channel TEXT, message TEXT)")
            rows=store("SELECT channel,message FROM voice_panel WHERE guild=?",(gid,))
            embed=discord.Embed(title="🔱 The Longhouse | Voice Controls",description="Join **Join to Create** to summon your own voice chamber. Use the buttons below while inside your room.",color=0x9333EA)
            embed.set_footer(text="Asgard Guardian • Voice Management")
            try:
                message=None
                if rows:
                    if rows[0][0]!=str(channel.id):
                        return await i.followup.send("Panel already configured in another channel. Keep using that channel.",ephemeral=True)
                    try: message=await channel.fetch_message(int(rows[0][1]))
                    except discord.NotFound: pass
                if message:
                    if message.author.id!=client.user.id:
                        return await i.followup.send("Stored panel is not owned by Guardian.",ephemeral=True)
                    await message.edit(embed=embed,view=Panel())
                else:
                    message=await channel.send(embed=embed,view=Panel(),allowed_mentions=discord.AllowedMentions.none())
                store("INSERT OR REPLACE INTO voice_panel VALUES (?,?,?)",(gid,str(channel.id),str(message.id)))
                panel_binding=(channel.id,message.id)
                logging.info("Voice control panel published and bound: guild=%s",guild.id)
            except discord.HTTPException:
                return await i.followup.send("Could not publish panel. Check channel permissions.",ephemeral=True)
        await i.followup.send("Voice controls published.",ephemeral=True)

    tree.add_command(group,guild=guild)
    return sweep,voice,Panel
