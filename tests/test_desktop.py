"""Collector controls use temporary ledgers and synthetic window snapshots only."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.request import urlopen

from focusledger import windows
from focusledger.agent import control, runner
from focusledger.agent.heartbeat import latest_heartbeat
from focusledger.cli import build_parser
from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.models import ActiveWindowSnapshot
from focusledger.server.app import _agent_status
from focusledger.services import autostart
from focusledger.services.settings import get_setting


class CollectorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="Focus Ledger & ")
        self.addCleanup(tmp.cleanup)
        self.cfg = build_default_config(Path(tmp.name))
        self.db = self.cfg.database_path
        self.conn = connect(self.db)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)

    def test_lock_excludes_a_second_process_and_releases_on_exit(self):
        code = (
            "from pathlib import Path; import sys; "
            "from focusledger.agent.control import collector_running; "
            "print(collector_running(Path(sys.argv[1])))"
        )
        with control.collector_lock(self.db) as acquired:
            self.assertTrue(acquired)
            result = subprocess.check_output([sys.executable, "-c", code, str(self.db)], text=True)
            self.assertEqual(result.strip(), "True")
            self.assertFalse(control.collector_running(self.db.with_name("other.db")))
        self.assertFalse(control.collector_running(self.db))

    def test_duplicate_cannot_clear_a_stop_or_collect(self):
        runner.request_stop(self.cfg)
        with control.collector_lock(self.db), patch.object(runner, "get_platform_adapter") as factory:
            self.assertFalse(runner.run_agent(self.cfg, runner.AgentRunOptions(once=True)))
            factory.assert_not_called()
        self.assertEqual(get_setting(self.conn, "agent_stop_requested"), "true")

    def test_pause_survives_reopen_and_expires_at_deadline(self):
        now = datetime(2026, 1, 2, 13, 45, tzinfo=timezone.utc)
        for minutes in (15, 60):
            until = control.pause(self.conn, str(minutes), now=now)
            boundary = now + timedelta(minutes=minutes)
            with closing(connect(self.db)) as reopened:
                self.assertEqual(control.paused_until(reopened, now=boundary-timedelta(seconds=1)), until)
                self.assertIsNone(control.paused_until(reopened, now=boundary))
        tomorrow = datetime.fromisoformat(control.pause(self.conn, "tomorrow", now=now.astimezone()))
        self.assertEqual(tomorrow.date(), now.astimezone().date() + timedelta(days=1))
        self.assertEqual((tomorrow.hour, tomorrow.minute, tomorrow.second), (0, 0, 0))
        control.pause(self.conn, "forever")
        self.assertEqual(control.paused_until(self.conn, now=now+timedelta(days=365)), "forever")
        control.resume(self.conn)
        self.assertIsNone(control.paused_until(self.conn))

    def test_paused_collector_skips_both_sensors_then_resumes(self):
        adapter = Mock()
        adapter.get_active_window.return_value = ActiveWindowSnapshot(
            datetime.now().astimezone(), 7, "Test.exe", None, "Synthetic", "10")
        def stop_after_one_read():
            runner.request_stop(self.cfg)
            return 0
        adapter.get_idle_seconds.side_effect = stop_after_one_read
        control.pause(self.conn, "forever")

        def wake(_):
            adapter.get_active_window.assert_not_called()
            adapter.get_idle_seconds.assert_not_called()
            self.assertEqual(windows.state(self.cfg)[0], "paused")
            status = _agent_status(self.conn, self.cfg)
            self.assertEqual(status["status"], "paused")
            self.assertFalse(status["stale"])
            control.resume(self.conn)

        with patch.object(runner, "get_platform_adapter", return_value=adapter), \
                patch.object(runner.time, "sleep", side_effect=wake):
            self.assertTrue(runner.run_agent(self.cfg, runner.AgentRunOptions()))
        adapter.get_active_window.assert_called_once()
        self.assertEqual(self.conn.execute("SELECT count(*) FROM raw_activity_events").fetchone()[0], 1)
        self.assertEqual(latest_heartbeat(self.conn)["status"], "stopped")

    def test_one_shot_while_paused_never_reads_window_or_leaves_live_heartbeat(self):
        control.pause(self.conn, "forever")
        with patch.object(runner, "get_platform_adapter") as factory:
            runner.run_agent(self.cfg, runner.AgentRunOptions(once=True))
            factory.return_value.get_active_window.assert_not_called()
        self.assertEqual(latest_heartbeat(self.conn)["status"], "stopped")
        self.assertEqual(control.paused_until(self.conn), "forever")

    def test_paused_stop_remains_paused_after_relaunch(self):
        control.pause(self.conn, "forever")
        with patch.object(runner, "get_platform_adapter") as factory, \
                patch.object(runner.time, "sleep", side_effect=lambda _: runner.request_stop(self.cfg)):
            runner.run_agent(self.cfg, runner.AgentRunOptions())
            factory.return_value.get_active_window.assert_not_called()
        self.assertEqual(latest_heartbeat(self.conn)["status"], "stopped")
        self.assertEqual(control.paused_until(self.conn), "forever")

    def test_only_failures_retry_and_retries_are_bounded(self):
        closing_app = Mock()
        closing_app.is_set.return_value = closing_app.wait.return_value = False
        with patch.object(windows, "run_agent", side_effect=RuntimeError("simulated")) as run, \
                self.assertLogs("focusledger.windows", level="ERROR"):
            windows.supervise(self.cfg, closing_app, Mock())
        self.assertEqual(run.call_count, 4)
        self.assertEqual([call.args[0] for call in closing_app.wait.call_args_list], [5, 20, 60])
        for normal in (False, True):
            with patch.object(windows, "run_agent", return_value=normal) as run:
                windows.supervise(self.cfg, threading.Event(), Mock())
                run.assert_called_once()

    def test_stop_in_backoff_cancels_restart(self):
        runner.request_stop(self.cfg)
        event = Mock()
        event.is_set.return_value = event.wait.return_value = False
        with patch.object(windows, "run_agent", side_effect=RuntimeError("simulated")) as run, \
                self.assertLogs("focusledger.windows", level="ERROR"):
            windows.supervise(self.cfg, event, Mock())
        run.assert_called_once()

    def test_dashboard_reuses_loopback_port_and_stops(self):
        dashboard = windows.Dashboard(self.cfg)
        self.addCleanup(dashboard.close)
        self.assertIsNone(dashboard.server)
        with patch("webbrowser.open", return_value=True) as browser:
            dashboard.open()
            url = browser.call_args.args[0]
            self.assertTrue(url.startswith("http://127.0.0.1:"))
            with urlopen(url, timeout=5) as page:
                self.assertEqual(page.status, 200)
                self.assertIn(b'href="/static/focusledger.svg"', page.read())
            with urlopen(url + "static/workspace.js", timeout=5) as script:
                self.assertIn(b'src="/static/focusledger.svg"', script.read())
            with urlopen(url + "static/focusledger.svg", timeout=5) as icon:
                self.assertEqual(icon.headers.get_content_type(), "image/svg+xml")
                self.assertIn(b"<svg", icon.read())
            dashboard.open(analyst=True)
            self.assertEqual(browser.call_args.args[0], url + "#analyst")
        dashboard.close()
        self.assertIsNone(dashboard.server)
        self.assertFalse(control.collector_running(self.db))


class DesktopTests(unittest.TestCase):
    def test_cli_commands(self):
        parser = build_parser()
        for args in ("pause", "pause 15", "pause tomorrow", "resume", "tray", "tray --open",
                     "tray --shortcut", "autostart install"):
            self.assertTrue(callable(parser.parse_args(args.split()).func))

    def test_task_settings_do_not_expire_or_require_admin(self):
        task = Mock()
        command = ("pythonw.exe", "-m focusledger tray", "D:/Work & Study")
        autostart._configure_task(task, "user", command)
        self.assertEqual(task.Principal.UserId, "user")
        self.assertEqual(task.Principal.LogonType, 3)
        self.assertEqual(task.Principal.RunLevel, 0)
        task.Triggers.Create.assert_called_once_with(9)
        self.assertEqual(task.Triggers.Create.return_value.UserId, "user")
        self.assertEqual(task.Settings.ExecutionTimeLimit, "PT0S")
        self.assertFalse(task.Settings.DisallowStartIfOnBatteries)
        self.assertFalse(task.Settings.StopIfGoingOnBatteries)
        self.assertEqual(task.Settings.MultipleInstances, 2)
        self.assertEqual((task.Settings.RestartCount, task.Settings.RestartInterval), (3, "PT1M"))
        action = task.Actions.Create.return_value
        self.assertEqual((action.Path, action.Arguments, action.WorkingDirectory), command)

    @unittest.skipUnless(sys.platform == "win32", "Windows tray")
    def test_tray_uses_the_dashboard_mark_and_preserves_status(self):
        normal = windows.badge()
        self.assertEqual(normal.getpixel((0, 0))[3], 0)
        self.assertEqual(normal.getpixel((128, 45)), (80, 214, 180, 255))
        self.assertEqual(normal.getpixel((82, 137)), (13, 37, 38, 255))
        self.assertEqual(normal.getpixel((203, 203)), (80, 214, 180, 255))
        paused = windows.badge("#FFB84C")
        self.assertEqual(paused.getpixel((203, 203)), (255, 184, 76, 255))
        self.assertEqual(paused.crop((0, 0, 256, 140)).tobytes(), normal.crop((0, 0, 256, 140)).tobytes())

    @unittest.skipUnless(sys.platform == "win32", "Windows shortcut")
    def test_shortcut_in_temporary_directory_does_not_start_sampling(self):
        from win32com.client.dynamic import Dispatch

        with tempfile.TemporaryDirectory(prefix="Ledger & demo ") as tmp, \
                patch.dict(os.environ, FOCUSLEDGER_DATA_DIR=tmp):
            path = windows.create_shortcut(Path(tmp))
            shortcut = Dispatch("WScript.Shell").CreateShortcut(str(path))
            self.assertTrue(Path(shortcut.TargetPath).is_file())
            self.assertTrue(shortcut.TargetPath.endswith("pythonw.exe"))
            self.assertIn("-m focusledger tray", shortcut.Arguments)
            # A Windows TEMP path may use an 8.3 alias. The launcher resolves it.
            self.assertIn(f'--data-dir "{Path(tmp).resolve()}"', shortcut.Arguments)
            self.assertTrue(shortcut.Arguments.endswith("--open"))
            from PIL import Image

            with Image.open(shortcut.IconLocation.rsplit(",", 1)[0]) as icon:
                self.assertTrue({(16, 16), (32, 32), (48, 48), (256, 256)} <= icon.ico.sizes())
                self.assertEqual(icon.convert("RGBA").tobytes(), windows.badge().tobytes())
            self.assertFalse((Path(tmp) / "focusledger.sqlite3").exists())
