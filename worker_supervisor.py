"""Bounded restart supervision for unexpectedly stopped background loops."""
import logging
import time
from discord.ext import tasks

RESTARTS={}
def supervise(client,workers):
    attempts={}
    @tasks.loop(minutes=1)
    async def watchdog():
        now=time.monotonic()
        for name,worker in workers:
            if worker.is_running():
                continue
            count,last=attempts.get(name,(0,-3600))
            if now-last<min(3600,60*2**min(count,6)):continue
            attempts[name]=(count+1,now)
            try:
                worker.start()
                RESTARTS[name]=RESTARTS.get(name,0)+1
                logging.warning("Restarted stopped worker %s",name)
            except Exception:
                logging.exception("Could not restart worker %s",name)
    @watchdog.before_loop
    async def ready():await client.wait_until_ready()
    return watchdog
