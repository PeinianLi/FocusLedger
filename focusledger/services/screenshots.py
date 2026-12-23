"""Optional Windows screenshots. Local, separate from activity exports, search and LLM tools."""
from __future__ import annotations

import io
import logging
import math
import os
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone

from focusledger.agent.control import paused_until
from focusledger.platform import screen_windows as screen
from focusledger.services.settings import get_setting

MIB = 1024 * 1024
DEFAULTS = dict(interval=30, days=7, limit_mb=2048, primary_only=False)
OPTIONS = dict(interval=(1, 5, 15, 30, 60, 120), days=(1, 3, 7, 14), limit_mb=(256, 512, 1024, 2048, 4096, 65536))
LOG = logging.getLogger(__name__)


def archive(config):
    return config.data_dir / "screenshots" / "frames.sqlite3"


def _open(path, create=False):
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path.resolve().as_uri() + ("?mode=rwc" if create else "?mode=rw"),
                         uri=True, timeout=2)
    db.row_factory = sqlite3.Row
    try:
        if create:
            db.executescript("""
                PRAGMA auto_vacuum=FULL;
                CREATE TABLE IF NOT EXISTS prefs(
                    id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL, rev INTEGER NOT NULL,
                    interval INTEGER NOT NULL, days INTEGER NOT NULL, limit_mb INTEGER NOT NULL,
                    primary_only INTEGER NOT NULL, result TEXT, checked REAL);
                INSERT OR IGNORE INTO prefs(id,enabled,rev,interval,days,limit_mb,primary_only)
                    VALUES(1,0,0,30,7,2048,0);
                CREATE TABLE IF NOT EXISTS frames(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, last_seen REAL NOT NULL,
                    display TEXT NOT NULL, is_primary INTEGER, x INTEGER, y INTEGER, w INTEGER, h INTEGER,
                    pixels_w INTEGER, pixels_h INTEGER, size INTEGER, image BLOB NOT NULL);
                CREATE INDEX IF NOT EXISTS frame_time ON frames(at);
                CREATE INDEX IF NOT EXISTS frame_sync ON frames(at,id,display,last_seen);
                CREATE INDEX IF NOT EXISTS frame_stats ON frames(display, last_seen, size);
            """)
        return db
    except Exception:
        db.close()
        raise


def _prefs(db):
    row = dict(db.execute("SELECT * FROM prefs WHERE id=1").fetchone())
    row.pop("id")  # Internal SQLite singleton key must never shadow the public sensor id.
    for key in ("enabled", "primary_only"):
        row[key] = bool(row[key])
    return row


def _trim(db, now, days, budget):
    db.execute("DELETE FROM frames WHERE at < ?", (now - 86400 * days,))
    # Include SQLite indexes and page overhead. FULL auto-vacuum returns pages on commit.
    page = db.execute("PRAGMA page_size").fetchone()[0]
    while True:
        live = db.execute("PRAGMA page_count").fetchone()[0] - db.execute("PRAGMA freelist_count").fetchone()[0]
        excess = live * page - budget
        if excess <= 0:
            return
        remove = []
        for key, size in db.execute("SELECT id,size FROM frames ORDER BY at,id LIMIT 100"):
            remove.append((key,))
            excess -= size
            if excess <= 0:
                break
        if not remove:
            return
        db.executemany("DELETE FROM frames WHERE id=?", remove)


def configure(path, options):
    if (set(options) != set(DEFAULTS) or type(options["primary_only"]) is not bool or
            any(type(options[k]) is not int or options[k] not in values for k, values in OPTIONS.items())):
        raise ValueError("请选择有效的截图间隔、天数和空间上限。")
    with closing(_open(path, True)) as db, db:
        db.execute("""UPDATE prefs SET enabled=1,rev=rev+1,interval=:interval,days=:days,
                   limit_mb=:limit_mb,primary_only=:primary_only,result=NULL,checked=NULL""", options)
        _trim(db, time.time(), options["days"], options["limit_mb"] * MIB)


def disable(path, *, clear=False):
    if not path.is_file():
        return
    with closing(_open(path)) as db, db:
        db.execute("UPDATE prefs SET enabled=0,rev=rev+1,result=NULL,checked=NULL")
        if clear:
            db.execute("DELETE FROM frames")


def enabled(path):
    if not path.is_file():
        return False
    with closing(_open(path)) as db:
        return _prefs(db)["enabled"]


def stats(path):
    info = dict(DEFAULTS, archive_bound=(path.parent / "archive-target.json").is_file(), enabled=False, count=0, bytes=0, last=None, result=None, checked=None, counts=[])
    if not path.is_file():
        return info
    with closing(_open(path)) as db:
        info.update(_prefs(db))
        for name, count, last in db.execute("SELECT display,count(*),max(last_seen) FROM frames GROUP BY display"):
            info["counts"].append(dict(display=name, count=count))
            info["count"] += count
            info["last"] = max(info["last"] or 0, last)
    info["bytes"] = path.stat().st_size
    for key in ("checked", "last"):
        if info[key]:
            info[key] = datetime.fromtimestamp(info[key], timezone.utc).isoformat()
    return info


# Compare a small RGB grid per display against its last SAVED image. Tiny edits
# accumulate until a refresh, so a long typing sequence cannot drift unnoticed.
BLOCK = 16
REFRESH_SECONDS = 300


def _preview(image):
    from PIL import Image
    width, height = image.size
    scale = min(1, 640 / max(width, height))
    size = tuple(max(1, round(edge * scale / BLOCK)) * BLOCK for edge in (width, height))
    return image.resize(size, Image.Resampling.BILINEAR).convert("RGB")


def _change(current, reference, elapsed):
    """Return 'same', 'minor' or 'save'. Never treat a clock rewind as a duplicate."""
    from PIL import ImageChops
    if current.size != reference.size or elapsed < 0:
        return "save"
    delta = ImageChops.difference(current, reference)
    if all(high <= 8 for _, high in delta.getextrema()):
        return "same"
    if elapsed >= REFRESH_SECONDS:
        return "save"

    import numpy as np
    pixels = np.asarray(delta).max(axis=2)
    height, width = pixels.shape
    blocks = pixels.reshape(height // BLOCK, BLOCK, width // BLOCK, BLOCK)
    strong = (blocks > 32).sum(axis=(1, 3))
    if np.count_nonzero(strong) > strong.size * .10:
        return "save"
    # Also keep local edits spanning a line of text or a dialog. A clock tick
    # or caret usually changes fewer pixels, even on a largely blank desktop.
    if strong.sum() >= 40 and np.count_nonzero(strong >= 4) >= 3:
        return "save"
    return "minor"


def _compress(image):
    from PIL import features
    buf = io.BytesIO()
    if features.check("webp"):
        image.save(buf, format="WEBP", quality=80, method=4)
    else:
        image.save(buf, format="JPEG", quality=76)
    return buf.getvalue()


def _encode(image, previous, now):
    from PIL import Image
    thumb = _preview(image)
    if previous and _change(thumb, previous[0], now - previous[1]) != "save":
        return None, previous[0]
    image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
    return screen.protect(_compress(image.convert("RGB"))), thumb


def _stopped(db):
    return paused_until(db) or get_setting(db, "agent_stop_requested") == "true"


class Recorder:
    """Called only by the existing singleton collector. No independent startup or upload."""
    def __init__(self, config):
        self.path = archive(config)
        self.idle_limit = max(1, min(config.idle_threshold_seconds, 180))
        self.next_check = self.next_trim = 0.0
        self.revision = None
        self.previous = {}
        self.last_check = None
        self.per_second = False

    def next_poll(self, now, poll_interval):
        # Only the 1 Hz mode counts capture + encoding towards the normal 1 s
        # poll. Never spin or queue missed pictures after a slow capture.
        if self.per_second and poll_interval == 1:
            return min(now + 1, max(now + .02, self.next_check))
        return now + poll_interval

    def tick(self, ledger, snapshot=None, idle=None, *, paused=False):
        clock = time.monotonic()
        if os.name != "nt" or clock < self.next_check:
            return
        self.per_second = False
        self.next_check = clock + 3
        try:
            if not self.path.is_file():
                self.previous.clear()
                return
            with closing(_open(self.path)) as db:
                self._tick(db, ledger, snapshot, idle, paused, clock, time.time())
        except Exception:
            # Never log windows, paths, exception text or any image data.
            self.previous.clear()
            self.next_check = clock + 30
            LOG.warning("Local screenshot skipped. Check the screenshot sensor.")
            try:
                with closing(_open(self.path)) as db, db:
                    db.execute("UPDATE prefs SET result='error',checked=? WHERE enabled AND rev=?",
                               (time.time(), self.revision))
            except Exception:
                pass

    def _tick(self, db, ledger, snapshot, idle, paused, clock, now):
        opts = _prefs(db)
        if clock >= self.next_trim:
            with db:
                _trim(db, now, opts["days"], opts["limit_mb"] * MIB)
            self.next_trim = clock + 900
        self.per_second = opts["enabled"] and not paused and opts["interval"] == 1
        if self.revision != opts["rev"] or paused or not opts["enabled"]:
            self.previous.clear()
            self.revision = opts["rev"]
        if paused or not opts["enabled"] or _stopped(ledger):
            return
        # Start new evidence after sleep or a gap, even for a static screen.
        if self.last_check is not None and not 0 <= now - self.last_check <= max(180, 2 * opts["interval"] + 5):
            self.previous.clear()
        self.last_check = now
        self.next_check = clock + opts["interval"]
        frames = []
        if idle is None or not math.isfinite(idle) or not 0 <= idle < self.idle_limit:
            result = "idle"
        elif shutil.disk_usage(self.path.parent).free < 1024 * MIB:
            result = "space"
        else:
            try:
                frames = screen.capture(snapshot, opts["primary_only"])
                result = "saved" if frames else "privacy"
            except Exception:
                result = "error"
        prepared = []
        for display, image in frames:
            try:
                previous = self.previous.get(display)
                # Age or capacity cleanup may have evicted a static monitor.
                if previous and not db.execute("SELECT 1 FROM frames WHERE id=?", (previous[2],)).fetchone():
                    previous = None
                data, thumb = _encode(image, previous, now)
                prepared.append((display, image.size, data, thumb, previous))
            finally:
                image.close()
        # A concurrent clear, disable, settings change or pause must win over in-flight work.
        keep = {}
        with db:
            db.execute("BEGIN IMMEDIATE")
            if _prefs(db)["rev"] != opts["rev"] or _stopped(ledger):
                self.previous.clear()
                return
            inserted = 0
            for display, pixels, data, thumb, previous in prepared:
                if data is None:
                    if db.execute("UPDATE frames SET last_seen=? WHERE id=?", (now, previous[2])).rowcount:
                        keep[display] = previous
                    continue
                x, y, right, bottom = display.box
                row = db.execute("""INSERT INTO frames(at,last_seen,display,is_primary,x,y,w,h,
                                  pixels_w,pixels_h,size,image) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                                 (now, now, display.name, display.primary, x, y, right-x, bottom-y,
                                  *pixels, len(data), data))
                keep[display] = (thumb, now, row.lastrowid)
                inserted += 1
            if inserted:
                _trim(db, now, opts["days"], opts["limit_mb"] * MIB)
            elif frames:
                result = "unchanged"
            db.execute("UPDATE prefs SET result=?,checked=?", (result, now))
        self.previous = keep
