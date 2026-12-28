import logging
import time
import os
import discord
from worker_supervisor import RESTARTS

ERRORS = {}
MODULES = {"twitch", "youtube", "audit_mirror", "patchnotes", "release_notes", "activity", "voice_rooms", "analytics", "local_backups", "service_alerts", "editing_notifications"}

class HealthLog(logging.Handler):
    def emit(self, record):
        module = record.module
        if module in MODULES:
            ERRORS[module] = (int(record.created), record.levelname)

def install():
    logging.getLogger().addHandler(HealthLog(logging.WARNING))

def database_status(guild):
    from archive import db
    con = db()
    try:
        con.execute("SELECT 1").fetchone()
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        counts = {}
        for name, table in (("twitch", "twitch_watch"), ("youtube", "youtube_watch"),
                            ("audit_mirror", "audit_mirror"), ("patchnotes", "patch_config"),
                            ("release_notes", "release_state"), ("activity", "activity_config"), ("voice_rooms","voice_config"), ("analytics","analytics_config"), ("local_backups","backup_config"), ("service_alerts","service_config"), ("editing_notifications","editing_workspace")):
            if table in tables and "guild" not in {r[1] for r in con.execute("PRAGMA table_info("+table+")")}:
                counts[name]=None
                continue
            counts[name] = con.execute("SELECT COUNT(*) FROM "+table+" WHERE guild=?", (str(guild),)).fetchone()[0] if table in tables else 0
        return counts
    finally:
        con.close()

def worker_status(name, worker, counts):
    if worker.failed():
        state = "Failed"
    elif not worker.is_running():
        state = "Stopped"
    elif counts is None:
        state = "Running; configuration unknown"
    elif name not in counts or counts[name] is None:
        state = "Running; configuration unknown"
    elif not counts[name]:
        state = "Disabled / no subscriptions"
    elif name == "twitch" and not (os.getenv("TWITCH_CLIENT_ID") and os.getenv("TWITCH_CLIENT_SECRET")):
        state = "Missing Twitch credentials"
    else:
        state = "Running; configured"
    if worker.next_iteration:
        state += f"\nNext scheduled cycle: <t:{int(worker.next_iteration.timestamp())}:R>"
    if name in ERRORS:
        stamp, level = ERRORS[name]
        state += f"\nLast observed {level.lower()}: <t:{stamp}:R>"
    state += f"\nSupervisor restarts: {RESTARTS.get(name,0)}"
    return state

