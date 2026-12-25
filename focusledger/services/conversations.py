"""Persist questions and final answers from local analyst conversations."""

from __future__ import annotations

import re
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
        "AND rowid <= (SELECT rowid FROM conversation_turns WHERE id = ?) ORDER BY rowid DESC LIMIT 9",
        (conversation_id, turn_id),
    )][::-1]


PAGE_SIZE = 12


def latest_page(conn: Connection) -> str | None:
    row = conn.execute(
        "SELECT c.id FROM conversations c WHERE source = 'page' AND EXISTS "
        "(SELECT 1 FROM conversation_turns t WHERE t.conversation_id = c.id) "
        "ORDER BY updated_at DESC, c.rowid DESC LIMIT 1"
    ).fetchone()
    return row["id"] if row else None


def require_page(conn: Connection, conversation_id: str) -> None:
    if not conn.execute("SELECT 1 FROM conversations WHERE id = ? AND source = 'page'",
                        (conversation_id,)).fetchone():
        raise ValueError("No such page conversation.")


def page_history(conn: Connection, conversation_id: str | None = None, *, before: str | None = None) -> dict:
    """Read one page. A stable cursor survives new answers and equal import timestamps."""
    if conversation_id is None:
        if before is not None:
            raise ValueError("Missing conversation for history cursor.")
        conversation_id = latest_page(conn)
        if conversation_id is None:
            return {"conversation_id": None, "turns": []}
    require_page(conn, conversation_id)
    sql = ("SELECT id, conversation_id, created_at, question, answer, model "
           "FROM conversation_turns WHERE conversation_id = ? ")
    params = [conversation_id]
    if before is not None:
        cursor = conn.execute(
            "SELECT created_at, rowid FROM conversation_turns WHERE conversation_id = ? AND id = ?",
            (conversation_id, before),
        ).fetchone()
        if cursor is None:
            raise ValueError("No such history cursor.")
        sql += "AND (created_at, rowid) < (?, ?) "
        params.extend(cursor)
    rows = conn.execute(sql + "ORDER BY created_at DESC, rowid DESC LIMIT ?", (*params, PAGE_SIZE + 1)).fetchall()
    turns = [dict(row) for row in reversed(rows[:PAGE_SIZE])]
    return {"conversation_id": conversation_id, "turns": turns,
            "before": turns[0]["id"] if len(rows) > PAGE_SIZE else None}


def response_style(text: str) -> str | None:
    """A format request is separate from an activity query or a persistent memory."""
    q = re.sub(r"\s+", "", text.lower())
    if re.search(r"(?:不想|不用|不要|别|不看|不需要|拒绝|不喜欢|去掉|太多|好多).{0,10}(?:表格|表哥|工具结果|列表|报表)|"
                 r"(?:表格|表哥|工具结果).{0,6}(?:太多|不想看)|自然语言|说人话|像聊天|用大白话|通俗一点", q):
        return "prose"
    if re.search(r"表格|制表|列表展示|列个表", q):
        return "table"
    if re.search(r"\b(no tables?|without (?:a )?table|plain (?:english|language)|in prose)\b", text, re.I):
        return "prose"
    if re.search(r"\b(?:as|in|use|show|give me) (?:a )?table\b", text, re.I):
        return "table"
    return None


def wants_prose(conn, conversation_id, question, history):
    """Use only the user's latest style signal in this thread, never assistant text."""
    style = response_style(question)
    if style:
        return style == "prose"
    if conversation_id:
        rows = conn.execute("SELECT question FROM conversation_turns WHERE conversation_id=? "
                            "ORDER BY created_at DESC, rowid DESC LIMIT 64", (conversation_id,))
        previous = (row[0] for row in rows)
    else:
        previous = (turn.get("question", "") for turn in reversed(history or []))
    for message in previous:
        style = response_style(message)
        if style:
            return style == "prose"
    return False


def recall_questions(conn: Connection, conversation_id: str, question: str, skip: int) -> list[dict]:
    """Look up explicitly referenced older user statements in this thread only.

    Rank literal topic overlaps in SQLite. No full chat export, embedding call,
    assistant-generated claims, or other threads in the model's recall block.
    """
    if not re.search(r"上次|之前|以前|前面|提过|说过|接着|上回|earlier|last time|previously", question, re.I):
        return []
    topic = re.sub(r"上次|之前|以前|前面|提过|说过|接着|上回|我们|关于|什么|那个|记得|聊过|讨论|怎么", " ", question)
    terms = [t for t in re.findall(r"[a-z0-9_-]{3,}", topic.lower())
             if t not in {"the", "earlier", "last", "time", "previously", "what", "was", "did", "about", "you", "said"}]
    for run in re.findall(r"[\u3400-\u9fff]{2,}", topic):
        terms.extend(run[i:i + 2] for i in range(len(run) - 1))
    terms = list(dict.fromkeys(terms))[:10]
    if not terms:
        return []
    score = " + ".join("(instr(lower(question), ?) > 0)" for _ in terms)
    rows = conn.execute(
        f"SELECT substr(created_at,1,10) AS date_utc, substr(question,1,400) AS excerpt, {score} AS hits "
        "FROM (SELECT created_at, question FROM conversation_turns WHERE conversation_id = ? "
        "ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET ?) "
        "ORDER BY hits DESC, created_at DESC LIMIT 3", (*terms, conversation_id, skip),
    )
    return [{"date_utc": r["date_utc"], "excerpt": r["excerpt"]} for r in rows if r["hits"]]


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
