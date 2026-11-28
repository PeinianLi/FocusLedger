from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import conversations


class ConversationStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "ledger.db"
        self.conn = connect(self.path)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)

    def test_migration_from_v11_preserves_ledger_and_creates_turn_index(self) -> None:
        self.conn.executescript(
            "DROP TABLE conversation_turns; DROP TABLE conversations; PRAGMA user_version = 11;"
            "INSERT INTO app_metadata VALUES ('keep', 'ledger', 'now');"
        )
        apply_migrations(self.conn)
        self.assertEqual(self.conn.execute("SELECT value FROM app_metadata WHERE key = 'keep'").fetchone()[0],
                         "ledger")
        indexes = self.conn.execute("PRAGMA index_list(conversation_turns)").fetchall()
        self.assertIn("idx_conversation_turns_conversation", [index["name"] for index in indexes])
        self.assertEqual(conversations.list_conversations(self.conn), [])

    def test_import_append_resume_and_list_after_reconnect(self) -> None:
        imported = [{"question": "first?", "answer": "one"}, {"question": "second?", "answer": "two"}]
        first = conversations.start(self.conn, "page", history=imported)
        conversations.start(self.conn, "cli")
        self.assertRegex(first, r"^c_[0-9a-f]{12}$")
        turn_id = conversations.append_turn(self.conn, first, "third?", "three", "local")
        self.assertRegex(turn_id, r"^t_[0-9a-f]{12}$")
        reader = connect(self.path)
        self.addCleanup(reader.close)
        recent = conversations.recent_turns(reader, first, 2)
        self.assertEqual([(t["question"], t["answer"]) for t in recent],
                         [("second?", "two"), ("third?", "three")])
        self.assertEqual(recent[1]["id"], turn_id)
        self.assertEqual(recent[0]["model"], "")
        self.assertEqual(recent[1]["model"], "local")
        self.assertEqual(len(conversations.recent_turns(reader, first, None)), 3)
        latest, = conversations.list_conversations(reader, 1)
        self.assertEqual((latest["id"], latest["source"], latest["turn_count"]), (first, "page", 3))

    def test_deletion_cascades_and_invalid_ids_do_not_create_conversations(self) -> None:
        first = conversations.start(self.conn, "cli")
        second = conversations.start(self.conn, "bench")
        for conversation_id in [first, second]:
            conversations.append_turn(self.conn, conversation_id, "hello", "world", "local")
        self.assertTrue(conversations.delete_conversation(self.conn, first))
        self.assertFalse(conversations.delete_conversation(self.conn, first))
        with self.assertRaises(ValueError):
            conversations.append_turn(self.conn, first, "invalid", "invalid", "local")
        with self.assertRaises(ValueError):
            conversations.recent_turns(self.conn, first, 0)
        self.assertEqual(len(conversations.recent_turns(self.conn, second, 1)), 1)
        self.assertEqual(conversations.delete_all(self.conn), 1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM conversation_turns").fetchone()[0], 0)
