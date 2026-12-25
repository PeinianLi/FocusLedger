from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from focusledger.db.connection import connect, db_session


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "session.sqlite"
        with db_session(self.path) as conn:
            conn.execute("CREATE TABLE items(value TEXT)")

    def test_success_commits_and_closes(self) -> None:
        with db_session(self.path) as conn:
            conn.execute("INSERT INTO items VALUES ('keep')")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        with db_session(self.path) as other:
            self.assertEqual(other.execute("SELECT value FROM items").fetchone()[0], "keep")

    def test_exception_rolls_back_and_closes(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "abort"):
            with db_session(self.path) as conn:
                conn.execute("INSERT INTO items VALUES ('discard')")
                raise RuntimeError("abort")
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")
        with db_session(self.path) as other:
            self.assertEqual(other.execute("SELECT count(*) FROM items").fetchone()[0], 0)

    def test_failed_initialization_closes_the_handle(self) -> None:
        with patch("focusledger.db.connection.sqlite3.connect") as create:
            create.return_value.execute.side_effect = sqlite3.OperationalError("busy")
            with self.assertRaises(sqlite3.OperationalError):
                connect(self.path)
            create.return_value.close.assert_called_once_with()
