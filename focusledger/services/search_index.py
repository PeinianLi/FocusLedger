"""Maintain the local text and timeline index. Embeddings are filled separately."""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from sqlite3 import Connection
from time import monotonic

from focusledger.services import activity, memory
from focusledger.services.privacy import PRIVATE_BROWSER_TITLE


TITLE_LIMIT = 200
MIN_TITLE_SECONDS = 30


@contextmanager
def write_batch(conn: Connection):
    """Commit an index batch atomically, including inside a caller's transaction."""
    conn.execute("SAVEPOINT search_batch")
    try:
        conn.execute("UPDATE app_metadata SET value = value WHERE 0")
        yield
    except BaseException:
        conn.execute("ROLLBACK TO search_batch")
        raise
    finally:
        conn.execute("RELEASE search_batch")


def _sync_memory(conn, config) -> None:
    current = {entry["id"]: entry["text"] for entry in memory.entries(conn, config)}
    previous = {row["ref"]: row for row in conn.execute(
        "SELECT id, ref, text FROM search_chunks WHERE kind = 'memory'"
    )}
    now = datetime.now(timezone.utc).isoformat()
    for ref, text in current.items():
        old = previous.pop(ref, None)
        if old is None:
            conn.execute("INSERT INTO search_chunks(kind, ref, text, updated_at) VALUES ('memory', ?, ?, ?)",
                         (ref, text, now))
        elif old["text"] != text:
            conn.execute("UPDATE search_chunks SET text = ?, updated_at = ? WHERE id = ?",
                         (text, now, old["id"]))
    conn.executemany("DELETE FROM search_chunks WHERE id = ?", [(row["id"],) for row in previous.values()])


def _title_days(conn, recent, start, end):
    # Include the markers in the union so a day removed from the ledger also
    # disappears from the index. Old raw days can still await retention.
    return conn.execute(
        """
        WITH sources(local_date, raw_count, archived) AS (
            SELECT local_date, COUNT(*), 0 FROM raw_activity_events
                WHERE local_date BETWEEN ?1 AND ?2 GROUP BY local_date
            UNION ALL
            SELECT DISTINCT local_date, 0, 1 FROM activity_segments WHERE local_date BETWEEN ?1 AND ?2
            UNION ALL
            SELECT local_date, 0, 0 FROM search_title_days WHERE local_date BETWEEN ?1 AND ?2
        ), days AS (
            SELECT local_date, SUM(raw_count) AS raw_count, MAX(archived) AS archived
            FROM sources GROUP BY local_date
        )
        SELECT d.local_date, d.raw_count, d.archived FROM days AS d
        LEFT JOIN search_title_days AS s USING(local_date)
        WHERE s.indexed_at IS NULL OR s.raw_count != d.raw_count
            OR (d.raw_count > 0 AND d.local_date >= ?3)
            OR (d.raw_count = 0 AND d.archived = 0)
        ORDER BY coalesce(s.indexed_at, ''), d.local_date DESC
        """, (start or "0001-01-01", end or "9999-12-31", recent),
    ).fetchall()


def _rank_titles(conn, day) -> list:
    totals = Counter()
    for segment in activity.list_timeline(conn, date.fromisoformat(day)):
        title = str(segment.get("window_title") or "").strip()
        if title and title.casefold() != PRIVATE_BROWSER_TITLE:
            app = str(segment.get("process_name") or "(unknown)")
            totals[app, title] += float(segment.get("duration_seconds") or 0)
    return sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))[:TITLE_LIMIT]


def _sync_title_day(conn, day, ranked) -> None:
    previous = {(row["app"], row["text"]): row for row in conn.execute(
        "SELECT id, app, text, seconds FROM search_chunks WHERE kind = 'title' AND local_date = ?", (day,)
    )}
    now = datetime.now(timezone.utc).isoformat()
    for (app, title), seconds in ranked:
        if seconds < MIN_TITLE_SECONDS:
            break
        old = previous.pop((app, title), None)
        if old is None:
            conn.execute(
                "INSERT INTO search_chunks(kind, ref, local_date, app, seconds, text, updated_at) "
                "VALUES ('title', ?, ?, ?, ?, ?, ?)", (f"{day}|{app}", day, app, seconds, title, now),
            )
        elif old["seconds"] != seconds:
            conn.execute("UPDATE search_chunks SET seconds = ?, updated_at = ? WHERE id = ?",
                         (seconds, now, old["id"]))
    conn.executemany("DELETE FROM search_chunks WHERE id = ?", [(row["id"],) for row in previous.values()])


def refresh(conn: Connection, config, *, rebuild: bool = False, deadline: float | None = None,
            kinds=None, start: str | None = None, end: str | None = None) -> dict[str, int]:
    """Refresh the requested sources. A monotonic deadline bounds work between title days."""
    kinds = set(("memory", "title", "turn") if kinds is None else kinds)
    with write_batch(conn):
        if rebuild:
            for kind in kinds:
                conn.execute("DELETE FROM search_chunks WHERE kind = ?", (kind,))
            if "title" in kinds:
                conn.execute("DELETE FROM search_title_days")
            if "turn" in kinds:
                conn.execute("INSERT INTO search_chunks(kind, ref, local_date, text, updated_at) "
                             "SELECT 'turn', ref, local_date, text, updated_at FROM searchable_turns")
        if not config.memory_enabled:
            conn.execute("DELETE FROM search_chunks WHERE kind = 'memory'")
        elif "memory" in kinds:
            _sync_memory(conn, config)
    updated = 0
    days = []
    if "title" in kinds:
        recent = date.today() - timedelta(days=max(config.raw_retention_days, 1) - 1)
        days = _title_days(conn, recent.isoformat(), start, end)
        for row in days:
            if deadline is not None and monotonic() >= deadline:
                break
            day = row["local_date"]
            # Materializing a dense day can take much longer than updating
            # its 200 rows. Let the collector write during that read, then
            # discard the snapshot if another connection changed the ledger.
            version = conn.execute("PRAGMA data_version").fetchone()[0]
            ranked = _rank_titles(conn, day)
            with write_batch(conn):
                if version != conn.execute("PRAGMA data_version").fetchone()[0]:
                    continue
                _sync_title_day(conn, day, ranked)
                if row["raw_count"] or row["archived"]:
                    conn.execute(
                        "INSERT INTO search_title_days(local_date, raw_count, indexed_at) VALUES (?, ?, ?) "
                        "ON CONFLICT(local_date) DO UPDATE SET raw_count=excluded.raw_count, "
                        "indexed_at=excluded.indexed_at",
                        (day, row["raw_count"], datetime.now(timezone.utc).isoformat()),
                    )
                else:
                    conn.execute("DELETE FROM search_title_days WHERE local_date = ?", (day,))
            updated += 1
    return {"title_days_updated": updated, "title_days_pending": len(days) - updated}
