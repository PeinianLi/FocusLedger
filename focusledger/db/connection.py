from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


def connect(database_path: Path) -> sqlite3.Connection:
    database_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(database_path)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn
    except BaseException:
        conn.close()
        raise


@contextmanager
def db_session(database_path: Path) -> Iterator[sqlite3.Connection]:
    """Commit or roll back pending work, then close the owned connection."""
    # sqlite3.Connection.__exit__ handles the transaction only.
    with closing(connect(database_path)) as conn, conn:
        yield conn
