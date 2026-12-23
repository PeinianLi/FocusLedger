"""End-to-end loopback checks using a disposable ledger and mock providers."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing, nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from focusledger.agent.heartbeat import write_heartbeat
from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.server.app import create_server
from focusledger.services import mail_sensor, outlook_bridge, sensors
from focusledger.services.report import render_report_html


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cfg = build_default_config(Path(temp.name))
        self.mail = self.cfg.data_dir / "mail" / "metadata.sqlite3"
        self.now = datetime.now(timezone.utc)
        with closing(connect(self.cfg.database_path)) as db:
            apply_migrations(db)
            write_heartbeat(db, device_id="fixture")
            start = datetime.now().astimezone().replace(hour=8, minute=50, second=0, microsecond=0)
            for table, cols, data in [("activity_segments", "process_name,window_title", ("Code", "PRIVATE")),
                                      ("attention_segments", "attention_state,attention_weight", ("active", 1))]:
                db.execute(f"INSERT INTO {table}(id,device_id,local_date,started_at,ended_at,"
                           f"duration_seconds,source,created_at,updated_at,{cols}) "
                           "VALUES('a','mock',?,?,?,1200,'test','x','x',?,?)",
                           (start.date().isoformat(), start.isoformat(),
                            (start+timedelta(minutes=20)).isoformat(), *data))
            db.commit()
        self.server = create_server(self.cfg, date.today())
        thread = threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        provider = patch.object(outlook_bridge, "active_session", side_effect=AssertionError("Real Outlook"))
        self.outlook = provider.start()
        self.addCleanup(provider.stop)

    def seed(self):
        self.mail.parent.mkdir()
        with closing(connect(self.mail)) as db, db:
            mail_sensor.initialize(db)
            for alias in ("home", "office"):
                db.execute("INSERT INTO account_keys VALUES(?,?)", (alias, b"PRIVATE"))
                for i in (0, 2, 7, 20):
                    moment = (self.now.astimezone()-timedelta(days=i)).replace(hour=0, minute=0, second=0)
                    db.execute("INSERT INTO events VALUES(?,?,?,?,?,?)",
                               (alias, f"PRIVATE{i}", "inbox" if alias=="home" else "sent",
                                moment.astimezone(timezone.utc).isoformat(), self.now.isoformat(), 0))

    def api(self, path, body=None, status=200, **headers):
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(self.server.url+"api/"+path, headers=headers,
                                     data=None if body is None else json.dumps(body).encode())
        try:
            response = urllib.request.urlopen(req, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            payload = json.load(response)
            self.assertEqual(response.status, status, payload)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            return payload

    def test_incomplete_today_is_not_silently_counted_as_a_fresh_zero(self):
        self.seed()
        now = self.now
        with closing(connect(self.mail)) as db, db:
            for alias, at in (("home", now), ("office", now-timedelta(days=2))):
                db.execute("INSERT INTO outlook_links VALUES(?,?,?)", (alias, alias, at.isoformat()))
                db.execute("INSERT INTO mail_scans VALUES(?,?,?,7)", (alias, at.isoformat(), "read"))
            db.execute("DELETE FROM events")
        item = self.api("overview")["sensors"][1]
        self.assertEqual(item["summary"]["synced_today"], 1)
        self.assertEqual(item["summary"]["linked_count"], 2)
        self.assertEqual(item["summary"]["totals"]["inbox"], 0)
        self.assertIn("1/2", item["suggestion"]["detail"])
        self.assertNotIn("office", json.dumps(item))
        with closing(connect(self.mail)) as db, db:
            db.execute("UPDATE outlook_links SET last_import=?", (now.isoformat(),))
            db.execute("UPDATE mail_scans SET at=?", (now.isoformat(),))
        current = self.api("overview")["sensors"][1]
        self.assertEqual(current["summary"]["synced_today"], 2)
        self.assertNotIn("suggestion", current)

    def test_only_complete_reads_in_local_day_count(self):
        self.seed()
        now = self.now.astimezone().replace(hour=9, minute=0, second=0)
        with closing(connect(self.mail)) as db, db:
            for alias in ("home", "office"):
                db.execute("INSERT INTO outlook_links VALUES(?,?,?)", (alias, alias, now.isoformat()))
            db.execute("INSERT INTO mail_scans VALUES('home',?,'empty_cache',7)", (now.isoformat(),))
        for instant in (now, now+timedelta(hours=16), now-timedelta(hours=1)):
            self.assertEqual(mail_sensor.dashboard(self.mail, 1, now=instant)["synced_today"], 0)
        with closing(connect(self.mail)) as db, db:
            db.execute("UPDATE mail_scans SET state='read'")
        for instant, expected in ((now, 1), (now+timedelta(hours=16), 0), (now-timedelta(hours=1), 0)):
            self.assertEqual(mail_sensor.dashboard(self.mail, 1, now=instant)["synced_today"], expected)

    def test_overview_is_aggregate_only(self):
        self.seed()
        response = self.api("overview")
        act, mail, screen = response["sensors"]
        self.assertEqual(screen["id"], "screenshots")
        self.assertFalse(screen["enabled"])
        self.assertNotIn("image", screen)
        self.assertEqual(act["state"], "running")
        self.assertEqual(act["summary"]["focus"], 1200)
        self.assertEqual([x["focus"] for x in act["summary"]["hours"][8:10]], [600, 600])
        self.assertEqual(mail["summary"]["totals"]["inbox"], 1)
        for value in ("PRIVATE", "office", "home", "title", "subject"):
            self.assertNotIn(value, json.dumps(response))
        self.assertEqual(self.api("sensors/mail?days=7")["totals"], {"inbox": 2, "sent": 2, "unknown": 0})
        result = self.api("sensors/mail?days=14")
        self.assertEqual(len(result["dates"]), 14)
        self.assertEqual(sum(p["sent"] for p in result["accounts"][1]["periods"]), 3)
        self.assertEqual(result["totals"]["inbox"], 3)
        self.assertEqual(result["accounts"][1]["daily"][-1]["sent"], 1)
        self.assertNotIn("PRIVATE", json.dumps(result))
        self.outlook.assert_not_called()

    def test_privacy_scopes_hide_and_block_reads(self):
        self.seed()
        self.api("sensors/mail/permission", {"name":"history", "enabled":False})
        self.api("sensors/activity/permission", {"name":"overview", "enabled":False})
        with patch.object(mail_sensor, "dashboard") as detail:
            self.api("sensors/mail", status=403)
            result = self.api("overview")
            self.assertTrue(all("summary" not in s for s in result["sensors"]))
            self.assertEqual(result["sensors"][1]["state"], "hidden")
            detail.assert_not_called()
        self.api("sensors/mail/forget", {"alias":"home", "confirm":"home"}, status=403)
        # Permissions survive a new registry. Activity detail is separate from the overview.
        self.server.sensors = sensors.Registry(self.cfg, lambda db, cfg: {"stale":True})
        self.api("sensors/mail", status=403)
        self.assertIn("activity", self.api("report"))
        self.api("sensors/mail/permission", {"name":"history", "enabled":True})
        self.assertEqual(self.api("sensors/mail")["account_count"], 2)

    def test_explicit_outlook_only_and_no_unintended_all_account_sync(self):
        self.api("sensors/mail/discover", {}, 403)
        self.api("sensors/mail/sync", {"days":7}, 403)
        self.api("sensors/mail/permission", {"name":"outlook","enabled":True})
        with patch.object(sensors, "outlook_thread", return_value=nullcontext()), \
                patch.object(outlook_bridge, "available", return_value={"stores":[]}) as available, \
                patch.object(outlook_bridge, "sync", return_value={}) as sync, \
                patch.object(outlook_bridge, "link", return_value={}) as link:
            self.api("overview")
            self.api("sensors/mail")
            available.assert_not_called()
            self.api("sensors/mail/discover", {})
            available.assert_called_once()
            self.api("sensors/mail/link", {"alias":"home", "code":"a"*16})
            link.assert_called_once_with(self.mail, "home", "a"*16)
            for alias in (None, [], "", "user@example.com"):
                self.api("sensors/mail/sync", {"days":7, "alias":alias}, 400)
            self.api("sensors/mail/sync", {"days":7, "alias":"home"})
            sync.assert_called_once_with(self.mail, 7, "home")
        self.outlook.assert_not_called()

    def test_pause_resume_and_lock(self):
        self.api("sensors/activity/pause", {"duration":"forever"})
        self.assertEqual(self.api("sensors")["sensors"][0]["state"], "paused")
        self.api("sensors/activity/resume", {})
        self.assertEqual(self.api("sensors")["sensors"][0]["state"], "running")
        self.api("sensors/activity/permission", {"name":"control","enabled":False})
        self.api("sensors/activity/pause", {"duration":"15"}, 403)
        with self.server.sensors.locks["mail"]:
            self.api("sensors/mail/forget", {}, 409)

    def test_validate_origin_types_and_removal(self):
        self.seed()
        path = "sensors/mail/forget"
        body = {"alias":"home","confirm":"home"}
        self.api(path, body, 403, Origin="https://example.invalid")
        self.api(path, body, 403, Host="example.invalid")
        self.api(path, body, 415, **{"Content-Type":"text/plain"})
        self.api(path, {"alias":"home","confirm":"office"}, 400)
        self.api("sensors/mail?days=366", status=400)
        self.api("sensors/mail?days=7&days=90", status=400)
        self.api("sensors/mail/send", {}, 404)
        self.api("sensors/mail/permission", {"name":"outlook", "enabled":"false"}, 400)
        self.api("sensors/mail/permission", {"name":"export", "enabled":True}, 400)
        self.assertEqual(self.api(path, body)["removed"], 4)
        self.assertEqual(self.api("sensors/mail")["account_count"], 1)

    def test_screenshot_config_requires_origin_and_keeps_sensor_id(self):
        import os
        if os.name != "nt":
            self.skipTest("Windows-only screenshot sensor")
        body = dict(consent=True, primary_only=True, interval=60, limit_mb=256, days=1)
        path = "sensors/screenshots/"
        self.api(path + "configure", body, 403)
        self.api(path + "configure", body, 403, Origin="https://invalid.example")
        headers = {"Origin": self.server.url.rstrip("/")}
        self.api(path + "configure", body, **headers)
        entry = next(x for x in self.api("sensors")["sensors"] if x["id"] == "screenshots")
        self.assertTrue(entry["enabled"] and entry["primary_only"])
        self.assertEqual(entry["interval"], 60)
        self.api(path + "disable", {}, **headers)
        self.assertFalse(self.api("sensors")["sensors"][-1]["enabled"])
        self.api(path + "clear", {}, 400, **headers)
        self.api(path + "clear", {"confirm": "clear-screenshots"}, **headers)

    def test_register_and_render_assets(self):
        class FutureSensor(sensors.Sensor):
            key, title, description = "future", "Demo", "Testing"
        reg = self.server.sensors
        reg.register(FutureSensor(self.cfg))
        with self.assertRaises(ValueError):
            reg.register(FutureSensor(self.cfg))
        self.assertEqual(self.api("sensors")["sensors"][-1]["id"], "future")
        self.api("sensors/future", status=403)
        self.api("sensors/future/delete", {}, 404)
        for path in ("", "static/workspace.js", "static/workspace.css"):
            with urllib.request.urlopen(self.server.url+path, timeout=5) as response:
                source = response.read().decode()
                self.assertNotIn("https://", source)
                self.assertNotIn("dangerouslySetInnerHTML", source)
                self.assertEqual(response.headers["X-Frame-Options"], "DENY")
        self.assertNotIn("workspace.js", render_report_html(self.api("report")))
