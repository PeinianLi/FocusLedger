import io
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from focusledger.cli import main
from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import analyst, conversations


class ConversationCommandTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        cfg = build_default_config(Path(directory.name))
        with closing(connect(cfg.database_path)) as conn:
            apply_migrations(conn)
        self.enterContext(patch("focusledger.commands.analyst_cmd.ensure_initialized", return_value=cfg))

    def run_command(self, *args):
        stream = io.StringIO()
        with redirect_stdout(stream):
            main(["analyst", *args])
        return stream.getvalue()

    def test_ask_continue_select_list_show_and_delete(self):
        used = []

        def reply(conn, config, question, *, conversation_id, **options):
            used.append(conversation_id)
            conversations.append_turn(conn, conversation_id, question, "Saved answer", "test-model")
            return analyst.AnalysisResult(question, "test-model", "Saved answer", "answer", 1, 0)

        with patch.object(analyst, "analyze", side_effect=reply):
            first = self.run_command("ask", "First question")
            self.run_command("ask", "Second conversation")
            self.run_command("ask", "--continue", "Continue second")
            self.run_command("ask", "--conversation", used[0], "Continue first")
        self.assertIn(used[0], first)
        self.assertNotEqual(used[0], used[1])
        self.assertEqual(used, [used[0], used[1], used[1], used[0]])
        listing = self.run_command("conversations", "list", "--limit", "1")
        self.assertIn(used[0], listing)
        self.assertNotIn(used[1], listing)
        shown = self.run_command("conversations", "show", used[0])
        self.assertLess(shown.index("First question"), shown.index("Continue first"))
        self.assertIn("Saved answer", shown)
        self.assertNotIn("Continue second", shown)
        self.run_command("conversations", "delete", used[0])
        with self.assertRaises(SystemExit):
            self.run_command("conversations", "show", used[0])
        self.assertIn(used[1], self.run_command("conversations", "list"))

    def test_continue_empty_and_delete_unknown(self):
        with self.assertRaisesRegex(SystemExit, "No conversation"):
            self.run_command("ask", "--continue", "Any updates?")
        with self.assertRaisesRegex(SystemExit, "Unknown conversation"):
            self.run_command("conversations", "delete", "missing")
        self.assertIn("No saved conversations", self.run_command("conversations", "list"))
