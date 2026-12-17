# Guardian database recovery

Never replace a live database. Backups are on the same volume, not disaster-proof offsite copies.

1. Use /backups status and /backups inspect to select and verify a backup. If possible export copies to secure storage outside Railway.
2. Arrange exclusive maintenance access to the volume with Guardian and every other database writer stopped. Do not proceed if your hosting environment cannot provide this. Do not run these steps in a shell alongside a running bot.
3. Identify DATABASE_PATH (normally /data/guardian.db). Preserve the current database and any journal, WAL and SHM sidecars together in a separate protected recovery directory before changing anything. If the database is readable, also create a consistent safety copy using SQLite's backup API. Verify that copy. Do not discard sidecars from an active or uncheckpointed database.
4. Use the Python standard library sqlite3 backup API to copy the selected backup, opened read-only, into a fresh staging database on the same filesystem. Run PRAGMA integrity_check on the staging database and require exactly ok. Confirm the expected guild and configuration. Do not overwrite the source backup.
5. With all writers still stopped, move the original database and its sidecars out of the live path, then rename the verified staging database into DATABASE_PATH. Preserve appropriate ownership and permissions. If any step fails, stop and restore the preserved original set before restarting.
6. Restart Guardian and inspect /health, /services status, /backups status and configured modules. Restoring old state may replay alerts or lose newer configuration and counters. Discord channel changes and messages are not rolled back.
7. If validation fails, stop all writers again, preserve the failed restored database and sidecars separately, and return the original preserved database set to its original paths before restarting.

No Discord command performs restoration. This procedure requires a maintenance environment with volume access; Railway access and a live restore drill have not been verified. Keep offsite copies encrypted and access restricted.
