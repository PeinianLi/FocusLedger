from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.models import ActiveWindowSnapshot
from focusledger.services import activity, conversations, memory, search_index


class SearchIndexTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cfg = build_default_config(Path(directory.name))
        self.conn = connect(self.cfg.database_path)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)

    def matches(self, phrase):
        return [row[0] for row in self.conn.execute(
            "SELECT text FROM search_fts WHERE search_fts MATCH ?", (f'"{phrase}"',)
        )]

    def archive(self, day, app, title, seconds):
        when = day + "T09:00:00+00:00"
        self.conn.execute(
            "INSERT INTO activity_segments(id, local_date, device_id, started_at, ended_at, "
            "duration_seconds, process_name, window_title, source, created_at, updated_at) "
            "VALUES (lower(hex(randomblob(6))),?,'device',?,?,?,?,?,'test',?,?)",
            (day, when, when, seconds, app, title, when, when),
        )

    def vector(self, ref):
        chunk_id = self.conn.execute("SELECT id FROM search_chunks WHERE ref = ?", (ref,)).fetchone()[0]
        self.conn.execute("INSERT INTO search_vectors VALUES (?, 'test', 1, ?)", (chunk_id, bytes(4)))
        self.conn.commit()
        return chunk_id

    def test_turn_triggers_cover_imports_new_turns_edits_and_cascaded_deletion(self):
        conv = conversations.start(self.conn, "page", history=[{"question": "Legacy", "answer": "First"}])
        turn = conversations.append_turn(self.conn, conv, "Final", "Transcript", "local")
        self.assertEqual(self.matches("Legacy"), ["Legacy\nFirst"])
        self.assertEqual(self.matches("Transcript"), ["Final\nTranscript"])
        self.vector(turn)
        self.conn.execute("UPDATE conversation_turns SET answer = 'Revised' WHERE id = ?", (turn,))
        self.assertEqual(self.matches("Transcript"), [])
        self.assertEqual(self.matches("Revised"), ["Final\nRevised"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM search_vectors").fetchone()[0], 0)
        self.vector(turn)
        conversations.delete_conversation(self.conn, conv)
        self.assertEqual(self.matches("Revised"), [])
        self.assertEqual(self.matches("Legacy"), [])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM search_vectors").fetchone()[0], 0)

    def test_memory_delta_reads_files_and_disabling_purges_index_without_file_access(self):
        change = memory.apply(self.conn, self.cfg, dict(op="add", file="notes", text="Original notebook"))
        search_index.refresh(self.conn, self.cfg, kinds=["memory"])
        chunk_id = self.vector(change["entry_id"])
        search_index.refresh(self.conn, self.cfg, kinds=["memory"])
        self.assertEqual(self.conn.execute("SELECT chunk_id FROM search_vectors").fetchone()[0], chunk_id)
        path = self.cfg.data_dir / "memory" / "notes.md"
        path.write_bytes(path.read_bytes().replace(b"Original notebook", b"Revised notebook"))
        search_index.refresh(self.conn, self.cfg, kinds=["memory"])
        self.assertEqual(self.matches("Original"), [])
        self.assertEqual(self.matches("Revised"), ["Revised notebook"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM search_vectors").fetchone()[0], 0)
        with patch.object(memory, "entries", side_effect=AssertionError("opened disabled memory")):
            search_index.refresh(self.conn, replace(self.cfg, memory_enabled=False))
            self.assertEqual(self.matches("Revised"), [])
        self.assertIn(b"Revised notebook", path.read_bytes())

    def test_archived_title_totals_threshold_cap_and_dates(self):
        day = "2026-02-10"
        self.archive(day, "editor", "paper", 20)
        self.archive(day, "editor", "paper", 25)
        self.archive(day, "browser", "\tpaper\u00a0", 40)
        self.archive(day, "browser", "short", 29.9)
        self.archive(day, "browser", "   ", 100000)
        self.archive(day, "browser", "[private browsing]", 100000)
        for i in range(203):
            self.archive(day, "other", f"candidate-{i}", 30)
        self.archive("2026-03-10", "browser", "Unrequested", 60)
        self.conn.commit()
        search_index.refresh(self.conn, self.cfg, kinds=["title"], end=day)
        rows = self.conn.execute("SELECT app, text, seconds FROM search_chunks ORDER BY seconds DESC").fetchall()
        self.assertEqual(len(rows), 200)
        self.assertEqual([tuple(r) for r in rows[:2]], [("editor", "paper", 45), ("browser", "paper", 40)])
        self.assertEqual(self.matches("private"), [])
        self.assertEqual(self.matches("Unrequested"), [])
        with patch.object(activity, "list_timeline", side_effect=AssertionError("re-read archived day")):
            self.assertEqual(search_index.refresh(self.conn, self.cfg, kinds=["title"], end=day)["title_days_updated"], 0)
        self.conn.execute("UPDATE activity_segments SET window_title='[private browsing]' WHERE window_title LIKE '%paper%'")
        self.assertEqual(self.matches("paper"), [])
        search_index.refresh(self.conn, self.cfg, kinds=["title"])
        self.assertEqual(self.matches("paper"), [])
        self.assertEqual(self.matches("Unrequested"), ["Unrequested"])

    def test_incremental_refresh_resumes_old_days_under_a_deadline(self):
        for day in ["2026-01-10", "2026-01-11", "2026-01-12"]:
            self.archive(day, "editor", day, 60)
        self.conn.commit()
        for pending in (2, 1, 0):
            with patch.object(search_index, "monotonic", side_effect=[0.0, 2.0]):
                result = search_index.refresh(self.conn, self.cfg, kinds=["title"], deadline=1.0)
                self.assertEqual(result, {"title_days_updated": 1, "title_days_pending": pending})
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM search_chunks").fetchone()[0], 3)

    def test_recent_raw_day_updates_seconds_without_discarding_unchanged_vector(self):
        today = date.today()
        start = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc)

        def record(index):
            activity.record_activity_snapshot(
                self.conn, device_id="bench",
                snapshot=ActiveWindowSnapshot(captured_at=start + timedelta(seconds=10 * index),
                                              process_id=1, process_name="editor", executable_path="editor",
                                              window_title="Article", window_handle="1"),
                segment_gap_seconds=15, idle_seconds=0.0,
            )

        for index in range(4):
            record(index)
        search_index.refresh(self.conn, self.cfg, kinds=["title"])
        ref = self.conn.execute("SELECT ref FROM search_chunks").fetchone()[0]
        chunk_id = self.vector(ref)
        record(4)
        search_index.refresh(self.conn, self.cfg, kinds=["title"])
        self.assertEqual(tuple(self.conn.execute("SELECT id, seconds FROM search_chunks").fetchone()),
                         (chunk_id, 40))
        self.assertEqual(self.conn.execute("SELECT chunk_id FROM search_vectors").fetchone()[0], chunk_id)

    def test_full_rebuild_backfills_existing_turn_and_recovers_missing_index(self):
        conv = conversations.start(self.conn, "bench")
        conversations.append_turn(self.conn, conv, "Recover", "Me", "local")
        self.conn.execute("DELETE FROM search_chunks")
        search_index.refresh(self.conn, self.cfg, rebuild=True)
        self.assertEqual(self.matches("Recover"), ["Recover\nMe"])

    def test_privacy_redaction_during_index_read_cannot_reintroduce_a_title(self):
        day = "2026-01-10"
        self.archive(day, "browser", "Previously visible", 60)
        self.conn.commit()
        rank = search_index._rank_titles

        def concurrent_redaction(conn, local_day):
            stale = rank(conn, local_day)
            writer = connect(self.cfg.database_path)
            try:
                with writer:
                    writer.execute("UPDATE activity_segments SET window_title='[private browsing]'")
            finally:
                writer.close()
            return stale

        with patch.object(search_index, "_rank_titles", concurrent_redaction):
            result = search_index.refresh(self.conn, self.cfg, kinds=["title"])
        self.assertEqual(result, {"title_days_pending": 1, "title_days_updated": 0})
        self.assertEqual(self.matches("visible"), [])
        self.assertEqual(search_index.refresh(self.conn, self.cfg, kinds=["title"])["title_days_pending"], 0)
