# Asgard Guardian
Private server administration and community automation for Asgard.

## Railway deployment (test server first)
1. Create a separate Discord application and bot. Enable Server Members Intent and Presence Intent in the Developer Portal. Keep the token secret.
2. Invite the bot to a disposable test server using bot and applications.commands scopes and Administrator permission. The configured server owner or a member with the Discord Administrator permission can run Guardian's restricted management commands; regular members cannot.
3. Create a separate Railway service from this repository's main branch. Enable automatic deployments from main; use one replica. Do not reuse Sentinel's service or database.
4. Attach a persistent volume mounted at /data before starting the service.
5. Set DISCORD_TOKEN, DISCORD_GUILD_ID (test server ID), DATABASE_PATH=/data/guardian.db. Optional TWITCH_CLIENT_ID and TWITCH_CLIENT_SECRET enable Twitch integration.
6. Start command is python bot.py (railway.json). Inspect logs and verify /health and /version. No public HTTP endpoint is needed.
7. Confirm volume persistence across redeployment. Back up the database separately using a consistent SQLite backup before production migration.

## Test checklist
- Confirm slash commands register, the server owner and Administrators can use restricted management commands, and regular members are rejected.
- Preview layout, create test channels, configure staff and roles; verify permissions using non-admin test accounts.
- Verify incremental preview/apply/history and changelog configuration; redeploy and check persistence.
- Validate join/leave, default role, moderation, raid alerts, AutoMod, audit mirror, Twitch, YouTube and patch links against real test data.
- Test archive and restore on disposable channels; confirm original IDs and messages survive.
- Confirm Sentinel remains operational independently. Do not archive cheater-watch.
- Run security preflight and review all conflicts. Do not migrate production until owner approves and live tests pass.

## Future updates
Merge reviewed PRs into main to trigger Railway redeployment when configured. Use /update preview and /update apply for approved additive layout changes. Enable /changelog configure in the private change-log channel. Existing roles, moves and permissions require separate review. No automatic destructive migration.

## Limitations
Configuration snapshots are not message exports or complete role backups. Partial Discord operations may require manual recovery. Publisher HTML patch detection needs live verification. Railway hosting and volume costs depend on usage. Never commit tokens.

Activity tracking is opt-in via /activity configure. Inform members before enabling. Reports are restricted to the server owner and Administrators and are sent only to inactive-members; timestamps are observations, not login records. No message content is stored. Disable tracking to clear observed timestamps. No automatic kicks.
