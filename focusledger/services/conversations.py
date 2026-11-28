"""Persist questions and final answers from local analyst conversations."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlite3 import Connection
from uuid import uuid4


def start(conn: Connection, source: str, *, history: list[dict[str, str]] | None = None) -> str:
    """Start a conversation, optionally importing turns from an older page client."""
    if source not in {"page", "cli", "bench"}:
        raise ValueError(f"Unknown conversation source: {source}")
    conversation_id = "c_" + uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with conn:
        conn.execute(
            "INSERT INTO conversations(id, started_at, updated_at, source) VALUES (?, ?, ?, ?)",
            (conversation_id, now, now, source),
        )
        if history:
            conn.executemany(
                "INSERT INTO conversation_turns(id, conversation_id, created_at, question, answer, model) "
                "VALUES (?, ?, ?, ?, ?, '')",
                [("t_" + uuid4().hex[:12], conversation_id, now, turn["question"], turn["answer"])
                 for turn in history if turn["question"] and turn["answer"]],
            )
    return conversation_id


def append_turn(conn: Connection, conversation_id: str, question: str, answer: str, model: str) -> str:
    turn_id = "t_" + uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with conn:
        updated = conn.execute(
            "UPDATE conversations SET updated_at = max(updated_at, ?) WHERE id = ?",
            (now, conversation_id),
        )
        if not updated.rowcount:
            raise ValueError(f"Unknown conversation: {conversation_id}")
        conn.execute(
            "INSERT INTO conversation_turns(id, conversation_id, created_at, question, answer, model) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (turn_id, conversation_id, now, question, answer, model),
        )
    return turn_id


def recent_turns(conn: Connection, conversation_id: str, limit: int | None) -> list[dict[str, str]]:
    """Return the latest turns in dialogue order. None includes the entire conversation."""
    if conn.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone() is None:
        raise ValueError(f"Unknown conversation: {conversation_id}")
    rows = conn.execute(
        "SELECT id, conversation_id, created_at, question, answer, model FROM conversation_turns "
        "WHERE conversation_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (conversation_id, -1 if limit is None else limit),
    ).fetchall()
    return [dict(row) for row in reversed(rows)]


def questions_through(conn: Connection, conversation_id: str, turn_id: str) -> list[str]:
    """Only user statements up to this turn can be evidence for memory curation."""
    return [row[0] for row in conn.execute(
        "SELECT question FROM conversation_turns WHERE conversation_id = ? "
        "AND rowid <= (SELECT rowid FROM conversation_turns WHERE id = ?) ORDER BY rowid",
        (conversation_id, turn_id),
    )]


def page_history(conn: Connection, conversation_id: str | None = None) -> dict:
    """Restore a selected page conversation, or the most recent answered page conversation."""
    if conversation_id is None:
        row = conn.execute(
            "SELECT c.id FROM conversations c WHERE source = 'page' AND EXISTS "
            "(SELECT 1 FROM conversation_turns t WHERE t.conversation_id = c.id) "
            "ORDER BY updated_at DESC, c.rowid DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return {"conversation_id": None, "turns": []}
        conversation_id = row["id"]
    elif conn.execute("SELECT 1 FROM conversations WHERE id = ? AND source = 'page'",
                      (conversation_id,)).fetchone() is None:
        raise ValueError("No such page conversation.")
    return {"conversation_id": conversation_id, "turns": recent_turns(conn, conversation_id, 10)}


def list_conversations(conn: Connection, limit: int = 20) -> list[dict[str, object]]:
    rows = conn.execute(
        "SELECT c.id, c.started_at, c.updated_at, c.source, "
        "(SELECT COUNT(*) FROM conversation_turns WHERE conversation_id = c.id) AS turn_count "
        "FROM conversations AS c ORDER BY c.updated_at DESC, c.rowid DESC LIMIT ?",
        (limit,),
    )
    return [dict(row) for row in rows]


def delete_conversation(conn: Connection, conversation_id: str) -> bool:
    with conn:
        return bool(conn.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,)).rowcount)


def delete_all(conn: Connection) -> int:
    with conn:
        return conn.execute("DELETE FROM conversations").rowcount
