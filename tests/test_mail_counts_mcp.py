"""Synthetic calendar, privacy and permission checks for the mail-only endpoint."""
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import mail_counts_mcp as bridge, mail_sensor, settings


class MailCountsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = replace(build_default_config(Path(tmp.name)), mcp_audit=False)
        self.ledger = connect(self.cfg.database_path)
        self.addCleanup(self.ledger.close)
        apply_migrations(self.ledger)
        for flag in ("analyst", "outlook"):
            settings.set_setting(self.ledger, "dashboard.mail." + flag, "1")
        self.path = self.cfg.data_dir / "mail" / "metadata.sqlite3"
        self.path.parent.mkdir()
        self.today = date.today()
        self.yesterday = self.today - timedelta(days=1)
        stamp = datetime.combine(self.yesterday, datetime.min.time()).replace(hour=18)
        self.read = stamp.astimezone(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.path)) as db, db:
            mail_sensor.initialize(db)
            for account in ("school", "other"):
                db.execute("INSERT INTO account_keys VALUES(?,?)", (account, b"hidden_salt"))
                db.execute("INSERT INTO outlook_links VALUES(?,?,?)", (account, "hidden_" + account, self.read))
                db.execute("INSERT INTO mail_scans VALUES(?,?,'read',7)", (account, self.read))
                for n, (direction, delta) in enumerate((("inbox", 0), ("sent", 1), ("inbox", 2))):
                    at = (stamp - timedelta(hours=delta)).astimezone(timezone.utc).isoformat()
                    db.execute("INSERT INTO events VALUES(?,?,?,?,?,0)",
                               (account, "private_key_" + str(n), direction, at, self.read))
        self.server = bridge.MailCountsServer(self.cfg, ["school"])
        self.rpc("initialize", {"protocolVersion": "2025-11-25"})

    def rpc(self, method, params):
        return self.server.handle_message({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def query(self, **args):
        return self.rpc("tools/call", {"name": "mail_counts", "arguments": args})

    def report(self, **args):
        result = self.query(**args)["result"]
        self.assertFalse(result["isError"])
        return json.loads(result["content"][0]["text"])

    def test_one_tool_and_no_escape_to_other_tools(self):
        tools = self.rpc("tools/list", {})["result"]["tools"]
        self.assertEqual([tool["name"] for tool in tools], ["mail_counts"])
        self.assertTrue(tools[0]["annotations"]["readOnlyHint"])
        self.assertIn("error", self.rpc("tools/call", {"name": "list_days"}))
        for args in (dict(account="other"), dict(period=[]), dict(body=True), dict(account=None)):
            self.assertIn("error", self.query(**args))

    def test_counts_and_no_identifiers(self):
        before = self.path.read_bytes()
        answer = self.report(period="yesterday")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(answer["recorded_total"], {"inbox": 2, "sent": 1})
        self.assertEqual(answer["start"], self.yesterday.isoformat())
        self.assertEqual(answer["accounts"][0]["coverage"], "仅部分快照")
        for secret in ("other", "hidden_", "private_key_", "message_key", "subject", "sender"):
            self.assertNotIn(secret, json.dumps(answer))

    def test_stale_snapshot_is_not_zero(self):
        answer = self.report()
        self.assertIsNone(answer["accounts"][0]["inbox"])
        self.assertNotIn("recorded_total", answer)

    def test_live_revocation_and_unlink(self):
        for flag in ("history", "overview", "analyst", "outlook"):
            settings.set_setting(self.ledger, "dashboard.mail." + flag, "0")
            self.assertTrue(self.query()["result"]["isError"])
            settings.set_setting(self.ledger, "dashboard.mail." + flag, "1")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM outlook_links WHERE account='school'")
        self.assertTrue(self.query()["result"]["isError"])

    def test_monday_and_lookback(self):
        monday = date(2026, 1, 5)
        self.assertEqual(bridge._range(monday, "last_week"), (date(2025, 12, 29), date(2026, 1, 4)))
        self.assertEqual(bridge._range(monday, "this_week"), (monday, monday))
        self.server = bridge.MailCountsServer(replace(self.cfg, mcp_max_days=1), ["school"])
        self.rpc("initialize", {"protocolVersion": "2025-11-25"})
        self.assertTrue(self.query(period="yesterday")["result"]["isError"])
