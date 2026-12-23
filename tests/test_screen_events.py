import os
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import screen_events as events
from focusledger.services import screenshots as sc


class EventTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = build_default_config(Path(tmp.name))
        self.path = sc.archive(self.cfg)
        sc.configure(self.path, sc.DEFAULTS)
        self.now = datetime.now().replace(hour=12, minute=0, second=30).timestamp()
        self.db = connect(self.cfg.database_path)
        self.addCleanup(self.db.close)
        apply_migrations(self.db)
        self.db.execute("INSERT INTO applications(id,process_name,first_seen_at) VALUES(1,'editor.exe','x')")
        self.db.execute("INSERT INTO applications(id,process_name,first_seen_at) VALUES(2,'mail.exe','x')")
        self.add_frame(self.now, "A")
        self.add_frame(self.now, "B")

    def add_frame(self, t, name):
        with closing(sc._open(self.path)) as db, db:
            db.execute("INSERT INTO frames(at,last_seen,display,size,image) VALUES(?,?,?,1,zeroblob(1))",
                       (t, t, name))

    def foreground(self, at, app, device=None):
        self.db.execute("""
            INSERT INTO raw_activity_events(device_id,captured_at_utc,local_date,application_id,source,idle_seconds,window_title)
            VALUES(?,?,?,?,'test',0,'never-copy-me')
        """, (device or self.cfg.device_id, datetime.fromtimestamp(at, timezone.utc).isoformat(),
              datetime.fromtimestamp(at).date().isoformat(), app))
        self.db.commit()

    def test_draft_collapses_screens_respects_clock_and_device(self):
        self.add_frame(self.now-30, "A")
        self.add_frame(self.now-280, "A")
        self.foreground(self.now-281, 1)
        self.foreground(self.now-31, 2)
        self.foreground(self.now-1, 1)
        self.foreground(self.now, 2, "another-device")
        self.foreground(self.now+1, 2)
        result = events.draft(self.cfg, 2)
        self.assertEqual([s.split()[-1] for s in result["steps"]], ["mail", "editor"])
        self.assertNotIn("never-copy", str(result))
        self.assertFalse(events.notes_path(self.cfg).exists())
        self.assertEqual(events.entries(self.cfg), [])

    def test_confirmed_notes_independent_from_expired_frames(self):
        event = events.draft(self.cfg, 1)
        with patch.object(events.screen, "protect", side_effect=lambda b:b[::-1]), \
                patch.object(events.screen, "unprotect", side_effect=lambda b:b[::-1]):
            for bad in (" ", "x"*501):
                with self.assertRaises(ValueError):
                    events.save(self.cfg, event, bad)
            events.save(self.cfg, event, "example approved manually")
            sc.disable(self.path, clear=True)
            with self.assertRaises(LookupError):
                events.save(self.cfg, event, "after deletion")
            note, = events.entries(self.cfg)
            self.assertEqual(note["text"], "example approved manually")
            events.remove(self.cfg, note["id"])
            self.assertEqual(events.entries(self.cfg), [])

    @unittest.skipUnless(os.name == "nt", "Windows user protection")
    def test_windows_encryption(self):
        raw = "synthetic note unavailable in plaintext"
        events.save(self.cfg, events.draft(self.cfg, 1), raw)
        self.assertNotIn(raw.encode(), events.notes_path(self.cfg).read_bytes())
        self.assertEqual(events.entries(self.cfg)[0]["text"], raw)
