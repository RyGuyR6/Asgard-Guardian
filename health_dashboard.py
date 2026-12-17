import logging
import time
import os
import discord

ERRORS = {}
MODULES = {"twitch", "youtube", "audit_mirror", "patchnotes", "release_notes", "activity"}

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
                            ("release_notes", "release_state"), ("activity", "activity_config")):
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
    return state
