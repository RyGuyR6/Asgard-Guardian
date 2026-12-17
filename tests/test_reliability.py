import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import analytics
import local_backups
import service_alerts as services

class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"DATABASE_PATH": str(Path(self.tmp.name) / "test.db")})
        env.start()
        self.addCleanup(env.stop)

    def test_outbox_baseline_changes_and_reset(self):
        event = {"name": "Example", "status": "investigating"}
        services.record("1", "Discord", {})
        services.record("1", "Discord", {"a": event})
        services.record("1", "Discord", {"a": event})
        services.record("1", "Discord", {})
        rows = services.sql("SELECT payload FROM service_outbox ORDER BY id")
        self.assertEqual([json.loads(r[0])["removed"] for r in rows], [False, True])
        services.record("2", "Discord", {})
        services.record("2", "Discord", {"a": event})
        services.reset("1", 0)
        self.assertEqual(services.sql("SELECT guild FROM service_outbox"), [("2",)])

    def test_initial_incident_is_baseline(self):
        services.record("1", "Discord", {"a": {"name": "Example", "status": "open"}})
        self.assertEqual(services.sql("SELECT id FROM service_outbox"), [])

    def test_riot_platform_validation(self):
        with self.assertRaises(ValueError):
            services.riot_incidents({"id": "euw1"})
        data = {"id": "na1", "maintenances": [{"maintenance_status": "complete"}], "incidents": []}
        self.assertEqual(services.riot_incidents(data), {})

    def test_analytics_opt_in(self):
        async def exercise():
            guild = SimpleNamespace(id=1)
            _, _, _, _, message = analytics.register(Mock(), Mock(), guild, Mock())
            msg = SimpleNamespace(guild=guild, author=SimpleNamespace(bot=False))
            await message(msg)
            self.assertEqual(analytics.query("SELECT count FROM analytics_daily"), [])
            analytics.query("INSERT INTO analytics_config VALUES (?,?,?,NULL)", ("1","2","2026-01-01"))
            await message(msg)
            await message(msg)
            msg.author.bot = True
            await message(msg)
            self.assertEqual(analytics.query("SELECT count FROM analytics_daily"), [(2,)])
        asyncio.run(exercise())

    def test_backup_integrity_and_source_preservation(self):
        services.reset("1", 42)
        target = Path(self.tmp.name) / "copy.sqlite"
        local_backups.write_backup(target)
        local_backups.verify(target)
        self.assertEqual(services.sql("SELECT channel FROM service_config"), [("42",)])
        bad = Path(self.tmp.name) / "bad.sqlite"
        bad.write_bytes(b"not a database")
        with self.assertRaises(Exception):
            local_backups.verify(bad)

if __name__ == "__main__":
    unittest.main()
