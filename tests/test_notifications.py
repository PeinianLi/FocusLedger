"""Desktop notices use the same permissions as the optional dashboard suggestions."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from focusledger import windows
from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import proactive, sensors, settings


class NoticeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = build_default_config(Path(tmp.name))
        self.db = connect(self.cfg.database_path)
        self.addCleanup(self.db.close)
        apply_migrations(self.db)
        self.registry = sensors.Registry(self.cfg, lambda *_: dict(status="running", stale=False))
        self.now = datetime(2026, 12, 22, 10, tzinfo=timezone.utc)
        self.send = Mock(return_value=True)
        self.activity = self.registry.get("activity")
        self.activity.summary = Mock(return_value={"hours":[dict(focus=3600)]*24})
        self.mail = self.registry.get("mail")
        self.mail.status = Mock(return_value={"state":"ready"})
        self.mail.summary = Mock(return_value={"linked_count":1, "last_read":None})

    def check(self, hours=0):
        return proactive.notify_desktop(self.db, self.registry,
                                         self.now + timedelta(hours=hours), self.send)

    def enable(self):
        settings.set_setting(self.db, proactive.DESKTOP_SETTING, "1")

    def test_opt_in_quiet_time_and_budget(self):
        self.assertFalse(self.check())
        self.enable()
        self.assertFalse(self.check(-3))
        self.assertFalse(self.check(12))
        self.activity.summary.assert_not_called()
        self.assertTrue(self.check())
        self.send.assert_called_once_with(proactive.DESKTOP_TEXT["activity"])
        self.assertFalse(self.check(1))
        self.assertTrue(self.check(2))
        self.send.assert_called_with(proactive.DESKTOP_TEXT["mail"])
        self.assertFalse(self.check(4))
        self.assertTrue(self.check(24))

    def test_dismissal_revocation_and_failure(self):
        self.enable()
        settings.set_setting(self.db, "dashboard.dismissed.activity", self.now.date().isoformat())
        settings.set_setting(self.db, "dashboard.mail.history", "0")
        self.assertFalse(self.check())
        self.activity.summary.assert_not_called()
        self.mail.status.assert_not_called()
        settings.set_setting(self.db, "dashboard.mail.history", "1")
        settings.set_setting(self.db, "dashboard.mail.suggestions", "0")
        self.assertFalse(self.check())
        settings.set_setting(self.db, "dashboard.mail.suggestions", "1")
        self.send.return_value = False
        self.assertFalse(self.check())
        self.send.return_value = True
        self.assertTrue(self.check())

    def test_manual_test_uses_same_notifier_without_budget(self):
        tray = windows.Tray.__new__(windows.Tray)
        tray.icon = Mock()
        self.assertTrue(tray.test_notification())
        tray.icon.notify.assert_called_once_with(proactive.TEST_MESSAGE, "FocusLedger")
        self.assertFalse(proactive.desktop_enabled(self.db))
        self.assertIsNone(settings.get_setting(self.db, "tray.proactive.last"))

    def test_locked_or_paused_never_notifies(self):
        tray = windows.Tray.__new__(windows.Tray)
        tray.cfg = self.cfg
        tray.desktop_reminders = True
        with patch("focusledger.platform.screen_windows.unlocked", return_value=False) as unlocked, \
                patch.object(proactive, "notify_desktop") as send:
            tray.check_reminders()
            unlocked.return_value = True
            settings.set_setting(self.db, "agent_pause_until", "forever")
            tray.check_reminders()
            send.assert_not_called()
