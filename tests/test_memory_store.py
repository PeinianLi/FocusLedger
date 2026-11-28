from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import memory


class MemoryStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cfg = build_default_config(Path(directory.name))
        self.conn = connect(self.cfg.database_path)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)
        self.notes = self.cfg.data_dir / "memory" / "notes.md"

    def apply(self, op, **kwargs):
        return memory.apply(self.conn, self.cfg, {"op": op, **kwargs})

    def test_user_edits_are_authoritative_and_logged_once(self):
        added = self.apply("add", file="notes", text="A notebook")
        initial, = memory.entries(self.conn, self.cfg)
        self.notes.write_bytes(self.notes.read_bytes().replace(b"A notebook", b"A journal"))
        current, = memory.entries(self.conn, self.cfg)
        self.assertEqual(current["text"], "A journal")
        for op in ("update", "delete"):
            with self.assertRaisesRegex(ValueError, "changed"):
                memory.apply(self.conn, self.cfg, {"op": op, "id": initial["id"], "text": "Outdated"},
                             expected=initial, by="agent")
        with self.assertRaisesRegex(ValueError, "changed"):
            memory.undo(self.conn, self.cfg, added["id"])
        self.assertEqual([change["op"] for change in memory.log(self.conn, self.cfg)], ["user_edit", "add"])
        self.notes.unlink()
        self.assertEqual(memory.entries(self.conn, self.cfg), [])
        self.assertNotIn("A notebook", self.notes.read_text(encoding="utf-8"))

    def test_stripped_metadata_exact_fallback_and_unrelated_formatting(self):
        self.apply("add", file="notes", text="Weekly notes")
        expected, = memory.entries(self.conn, self.cfg)
        self.notes.write_bytes(b"\xef\xbb\xbf# My notes\r\n\r\nA paragraph.\r\n* Weekly notes\r\n- Private note")
        plain = memory.entries(self.conn, self.cfg)
        self.assertTrue(all(entry["by"] == "user" for entry in plain))
        self.assertEqual(plain, memory.entries(self.conn, self.cfg))
        operation = {"op": "update", "id": expected["id"], "text": "Weekly journal"}
        change = memory.apply(self.conn, self.cfg, operation, expected=expected, by="agent",
                              conversation_id="c_000000000abc", turn_id="t_000000000def")
        self.assertEqual(change["before_text"], "Weekly notes")
        self.assertEqual(change["turn_id"], "t_000000000def")
        data = self.notes.read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf# My notes\r\n\r\nA paragraph.\r\n* Weekly journal <!-- "))
        self.assertEqual(data.count(b"<!-- id:"), 2)
        self.assertFalse(data.endswith(b"\n"))
        self.assertEqual([entry["by"] for entry in memory.entries(self.conn, self.cfg)], ["agent", "user"])

    def test_undo_add_update_and_delete(self):
        added = self.apply("add", file="goals", text="Original")
        updated = self.apply("update", id=added["entry_id"], text="Later")
        deleted = self.apply("delete", id=added["entry_id"])
        self.assertEqual(memory.entries(self.conn, self.cfg), [])
        for change, text in [(deleted, "Later"), (updated, "Original"), (added, None)]:
            restored = memory.undo(self.conn, self.cfg, change["id"])
            self.assertTrue(restored["undone_at"])
            self.assertEqual([entry["text"] for entry in memory.entries(self.conn, self.cfg)],
                             [text] if text else [])
            with self.assertRaises(ValueError):
                memory.undo(self.conn, self.cfg, change["id"])

    def test_old_undo_rejects_later_edits_even_when_the_text_matches_again(self):
        added = self.apply("add", file="notes", text="Plan A")
        changed = self.apply("update", id=added["entry_id"], text="Plan B")
        restored = self.apply("update", id=added["entry_id"], text="Plan A")
        with self.assertRaisesRegex(ValueError, "changed"):
            memory.undo(self.conn, self.cfg, added["id"])
        self.assertEqual(memory.entries(self.conn, self.cfg)[0]["text"], "Plan A")
        for operation in (restored, changed, added):
            memory.undo(self.conn, self.cfg, operation["id"])
        self.assertEqual(memory.entries(self.conn, self.cfg), [])

    def test_observed_hand_edits_invalidate_only_the_affected_entry(self):
        first = self.apply("add", file="notes", text="Plan A")
        second = self.apply("add", file="notes", text="Another entry")
        for old, new in [(b"Plan A", b"Plan B"), (b"Plan B", b"Plan A")]:
            self.notes.write_bytes(self.notes.read_bytes().replace(old, new))
            memory.entries(self.conn, self.cfg)
        with self.assertRaisesRegex(ValueError, "changed"):
            memory.undo(self.conn, self.cfg, first["id"])
        memory.undo(self.conn, self.cfg, second["id"])
        self.assertEqual([e["text"] for e in memory.entries(self.conn, self.cfg)], ["Plan A"])

    def test_limits_invalid_file_and_multiline_text(self):
        for file, text in (("../notes", "Hello"), ("notes", ""), ("goals", "a" * 301),
                           ("notes", "Fake metadata <!-- id:m_abc -->")):
            with self.assertRaises(ValueError):
                self.apply("add", file=file, text=text)
        self.apply("add", file="agreements", text="Line one\nline two")
        self.assertEqual(memory.entries(self.conn, self.cfg)[0]["text"], "Line one line two")
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.apply("add", file="notes", text="Line one line two")
        self.notes.write_text("".join(f"- Note {i}\n" for i in range(199)), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "200"):
            self.apply("add", file="preferences", text="Another")

    def test_competing_editor_preserved_and_failed_write_rolls_back_log(self):
        self.apply("add", file="notes", text="First")
        original_replace = memory._Document.replace

        def concurrent_save(doc, item, value):
            data = original_replace(doc, item, value)
            doc.path.write_text("- User saved first", encoding="utf-8")
            return data

        with patch.object(memory._Document, "replace", concurrent_save), self.assertRaisesRegex(ValueError, "changed"):
            self.apply("add", file="notes", text="Second")
        self.assertEqual(self.notes.read_text(encoding="utf-8"), "- User saved first")
        self.assertEqual([change["op"] for change in memory.log(self.conn, self.cfg)], ["user_edit", "add"])
        self.assertEqual({p.stem for p in self.notes.parent.iterdir()}, set(memory.FILES))

    def test_two_connection_writers_keep_both_additions(self):
        def save(text):
            conn = connect(self.cfg.database_path)
            try:
                memory.apply(conn, self.cfg, {"op": "add", "file": "notes", "text": text})
            finally:
                conn.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(save, ["Writer one", "Writer two"]))
        self.assertEqual({e["text"] for e in memory.entries(self.conn, self.cfg)}, {"Writer one", "Writer two"})
        self.assertEqual([change["op"] for change in memory.log(self.conn, self.cfg)], ["add", "add"])

    def test_disabled_memory_does_not_open_files_or_audit_log(self):
        disabled = replace(self.cfg, memory_enabled=False)
        self.assertEqual(memory.entries(self.conn, disabled), [])
        self.assertEqual(memory.log(self.conn, disabled), [])
        with self.assertRaisesRegex(ValueError, "disabled"):
            memory.apply(self.conn, disabled, {"op": "add", "file": "goals", "text": "Go running"})
        with self.assertRaisesRegex(ValueError, "disabled"):
            memory.undo(self.conn, disabled, "any")
        self.assertFalse(self.notes.parent.exists())
