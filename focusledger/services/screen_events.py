"""Optional local, user-confirmed event notes. No automatic writes or model access."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from focusledger.platform import screen_windows as screen
from focusledger.services.screenshots import archive


def _read(path):
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    return db


def notes_path(config):
    return archive(config).with_name("event-notes.sqlite3")


def frame(config, frame_id):
    with closing(_read(archive(config))) as db:
        entry = db.execute("SELECT at, display, image FROM frames WHERE id=?", (frame_id,)).fetchone()
    if entry is None:
        raise LookupError("画面已过期或清空。")
    return entry


def _foreground(db, device, instant):
    # Foreground belongs to the desktop, not necessarily the selected monitor.
    dt = datetime.fromtimestamp(instant)
    start = datetime.fromtimestamp(instant - 3, timezone.utc).isoformat()
    end = datetime.fromtimestamp(instant, timezone.utc).isoformat()
    row = db.execute("""
        SELECT a.process_name, r.idle_seconds FROM raw_activity_events r
        LEFT JOIN applications a ON a.id=r.application_id
        WHERE r.local_date=? AND r.device_id=? AND r.captured_at_utc BETWEEN ? AND ?
        ORDER BY r.captured_at_utc DESC LIMIT 1
    """, (dt.date().isoformat(), device, start, end)).fetchone()
    if not row or not row[0] or row[1] is None or not 0 <= row[1] < 180 or screen.sensitive(row[0]):
        return None
    return row[0].removesuffix(".exe")[:64]


def draft(config, frame_id):
    """Sample foreground applications at saved instants in the preceding five minutes."""
    with closing(_read(archive(config))) as db:
        current = db.execute("SELECT at,display FROM frames WHERE id=?", (frame_id,)).fetchone()
        if current is None:
            raise LookupError("画面已过期或清空。")
        end = current["at"]
        times = [r[0] for r in db.execute(
            "SELECT DISTINCT at FROM frames WHERE at BETWEEN ? AND ? ORDER BY at DESC", (end-300, end))]
    nearby = []
    for at in times:
        if nearby and nearby[-1] - at > 150:
            break
        nearby.append(at)
    steps = []
    last = None
    with closing(_read(config.database_path)) as db:
        for instant in reversed(nearby):
            app = _foreground(db, config.device_id, instant)
            if app and app != last:
                steps.append(datetime.fromtimestamp(instant).strftime("%H:%M:%S") + "  " + app)
            last = app
    return dict(frame_id=frame_id, at=end, display=current["display"], steps=steps)


def save(config, event, text):
    note = text.strip()
    if not 1 <= len(note) <= 500:
        raise ValueError("事件笔记需为 1 至 500 个字符。")
    # No OCR text, application list or image is attached behind the user's back.
    blob = screen.protect(note.encode("utf-8"))
    if frame(config, event["frame_id"])["at"] != event["at"]:
        raise LookupError("画面已失效。")
    with closing(sqlite3.connect(notes_path(config), timeout=2)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS notes(
            id INTEGER PRIMARY KEY AUTOINCREMENT, frame_id INTEGER, at REAL, note BLOB NOT NULL)""")
        db.execute("INSERT INTO notes(frame_id,at,note) VALUES(?,?,?)", (event["frame_id"],event["at"],blob))


def entries(config):
    path = notes_path(config)
    if not path.is_file():
        return []
    with closing(_read(path)) as db:
        return [dict(id=r["id"], at=r["at"], frame_id=r["frame_id"],
                     text=screen.unprotect(r["note"]).decode("utf-8"))
                for r in db.execute("SELECT * FROM notes ORDER BY at DESC, id DESC")]


def remove(config, key):
    with closing(sqlite3.connect(notes_path(config).resolve().as_uri()+"?mode=rw", uri=True)) as db, db:
        db.execute("DELETE FROM notes WHERE id=?", (key,))
