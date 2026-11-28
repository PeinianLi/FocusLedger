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
from focusledger.services import analyst, memory


class MemoryCommandTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.config = build_default_config(Path(root.name))
        with closing(connect(self.config.database_path)) as conn:
            apply_migrations(conn)
        self.enterContext(patch("focusledger.commands.analyst_cmd.ensure_initialized", return_value=self.config))

    def command(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            main(["analyst", *args])
        return output.getvalue()

    def test_memory_commands_and_ambiguous_keyword(self):
        self.assertEqual(self.command("memory", "path").strip(), str(self.config.data_dir / "memory"))
        self.command("memory", "add", "Write daily.", "--file", "goals")
        self.command("memory", "add", "Walk daily.")
        with self.assertRaisesRegex(SystemExit, "Several"):
            self.command("memory", "forget", "daily")
        with closing(connect(self.config.database_path)) as conn:
            goal = next(e for e in memory.entries(conn, self.config) if e["file"] == "goals")
        self.command("memory", "forget", "wAlK")
        self.command("memory", "forget", goal["id"])
        with closing(connect(self.config.database_path)) as conn:
            change = memory.log(conn, self.config)[0]
        self.assertIn(change["id"], self.command("memory", "log"))
        self.command("memory", "undo", change["id"])
        shown = self.command("memory", "show")
        self.assertIn("goals.md", shown)
        self.assertIn("Write daily.", shown)
        self.assertNotIn("Walk daily.", shown)

    def test_ask_discloses_memory_operations_and_errors(self):
        result = analyst.AnalysisResult("Q", "test", "Answer.", "answered", 1, 0)
        result.memory_changes = [{"id": "log_id", "op": "add", "before_text": None,
                                  "after_text": "Write daily."}]
        result.memory_notices = ["This memory was rejected."]
        with patch.object(analyst, "analyze", return_value=result):
            output = self.command("ask", "Q")
        self.assertIn("-- Remembered: Write daily. (undo: log_id)", output)
        self.assertIn("-- Memory: This memory was rejected.", output)

