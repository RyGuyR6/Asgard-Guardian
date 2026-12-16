"""Owner-approved native Discord AutoMod rules."""
import discord
from discord import app_commands

def specifications():
    return {
        "Asgard Guardian | Slurs": discord.AutoModTrigger(presets=discord.AutoModPresets(slurs=True)),
        "Asgard Guardian | Spam": discord.AutoModTrigger(type=discord.AutoModRuleTriggerType.spam),
        "Asgard Guardian | Mentions": discord.AutoModTrigger(mention_limit=5),
    }

def register(tree,guild,owner_only,lock):
    group=app_commands.Group(name="automod",description="Owner-approved native content protection")

    @group.command(name="preview",description="Preview native filters without changes")
    async def preview(i:discord.Interaction):
        if not await owner_only(i): return
        await i.response.send_message("Proposed: Discord slur preset, native spam filter, maximum 5 unique mentions. Block messages only. No general profanity filter or automatic timeout. Existing rules remain unchanged.",ephemeral=True)

    @group.command(name="apply",description="Create missing native filters with optional private alerts")
    async def apply(i:discord.Interaction,confirm:bool,alerts:discord.TextChannel=None):
        if not await owner_only(i): return
        if not confirm:
            await i.response.send_message("Confirmation required.",ephemeral=True)
            return
        await i.response.defer(ephemeral=True)
        async with lock:
            from members import private_log
            if alerts and not private_log(alerts):
                await i.followup.send("Select a restricted private alert channel.",ephemeral=True)
                return
            created=[]
            skipped=[]
            try:
                existing=await i.guild.fetch_automod_rules()
                for name,trigger in specifications().items():
                    if any(r.name==name for r in existing):
                        skipped.append(name)
                        continue
                    actions=[discord.AutoModRuleAction(custom_message="Asgard Guardian: message blocked by server policy.")]
                    if alerts:
                        actions.append(discord.AutoModRuleAction(channel_id=alerts.id))
                    await i.guild.create_automod_rule(name=name,event_type=discord.AutoModRuleEventType.message_send,trigger=trigger,actions=actions,enabled=True,reason="Owner-approved Guardian content protection")
                    created.append(name)
            except discord.HTTPException as exc:
                await i.followup.send(f"Stopped: {exc}. Created: {', '.join(created) or 'none'}. Review native AutoMod settings before retrying.",ephemeral=True)
                return
            await i.followup.send("Created: "+(", ".join(created) or "none")+"\nExisting, unchanged: "+(", ".join(skipped) or "none"),ephemeral=True)

    @group.command(name="status",description="Inspect existing native AutoMod rules")
    async def status(i:discord.Interaction):
        if not await owner_only(i): return
        await i.response.defer(ephemeral=True)
        try:
            rules=await i.guild.fetch_automod_rules()
            await i.followup.send(("\n".join(f"{r.id} | {r.name} | {'enabled' if r.enabled else 'disabled'}" for r in rules) or "No rules.")[:1900],ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            await i.followup.send("Cannot read rules; check Manage Server permission.",ephemeral=True)

    tree.add_command(group,guild=guild)
