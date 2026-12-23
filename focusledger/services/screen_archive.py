"""Replicate only already-encrypted frames to a user-bound Windows volume."""
from __future__ import annotations

import argparse
from contextlib import closing
import ctypes
import json
from pathlib import Path
import secrets
import shutil
import sqlite3
import time

from focusledger.config import load_config
from focusledger.services.screenshots import archive, _trim

LIMIT = 1_000_000_000_000  # 1 decimal TB
DAYS = 365
RESERVE = 1024**3
SIGNATURE = bytes.fromhex("01000000D08C9DDF0115D1118C7A00C04FC297EB")
FOLDER = Path("FocusLedger") / "screenshots"
DB = "archive.sqlite3"
MARKER = "volume-token.txt"
COLUMNS = "at,last_seen,display,is_primary,x,y,w,h,pixels_w,pixels_h,size,image"


def volume(root):
    buf = ctypes.create_unicode_buffer(128)
    if not ctypes.WinDLL("kernel32", use_last_error=True).GetVolumeNameForVolumeMountPointW(
            ctypes.c_wchar_p(str(root)), buf, len(buf)):
        raise OSError("Volume offline")
    return buf.value.casefold()


def _folder(root):
    dest = root / FOLDER
    for p in (dest.parent, dest, dest / MARKER, dest / DB):
        if p.is_symlink() or getattr(p, "is_junction", lambda: False)() or p.resolve() != p.absolute():
            raise OSError("Unexpected archive location")
    return dest


def bind(source, root, expected):
    if root != Path(root.anchor) or not root.drive or volume(root) != expected.casefold():
        raise ValueError("Unexpected volume")
    if not source.is_file() or source.drive.casefold() == root.drive.casefold():
        raise ValueError("Expected a separate disk and an existing screenshot cache")
    cfg = source.parent / "archive-target.json"
    if cfg.exists():
        raise FileExistsError("An archive is already configured")
    dest = _folder(root)
    dest.mkdir(parents=True, exist_ok=False)
    token = secrets.token_hex(20)
    (dest / MARKER).write_text(token, encoding="ascii")
    with cfg.open("x", encoding="utf-8") as f:
        json.dump(dict(root=str(root), volume=expected.casefold(), token=token), f)


def target(source):
    cfg = json.loads((source.parent / "archive-target.json").read_text(encoding="utf-8"))
    if (not isinstance(cfg, dict) or any(not isinstance(cfg.get(k), str) or not cfg[k]
                                         for k in ("root", "volume", "token"))):
        raise ValueError("Invalid archive binding")
    root = Path(cfg["root"])
    if root != Path(root.anchor) or not root.drive or volume(root) != cfg["volume"]:
        raise OSError("Archive disk offline")
    dest = _folder(root)
    if (dest / MARKER).read_text(encoding="ascii") != cfg["token"]:
        raise OSError("Wrong archive")
    return dest / DB


def _reader(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=3)


def _changes(src, out, since, now):
    """Read bounded metadata windows. Never scan the year of archived blobs."""
    cursor = None
    while True:
        page = src.execute(
            "SELECT id,at,display,last_seen FROM frames WHERE at>=? AND at<=? "
            "AND (at,id)>(?,?) ORDER BY at,id LIMIT 2048",
            (since, now, *(cursor or (since, -1))),
        ).fetchall()
        if not page:
            return
        cursor = page[-1][1], page[-1][0]
        existing = {(at, name): seen for at, name, seen in out.execute(
            "SELECT at,display,last_seen FROM frames WHERE at BETWEEN ? AND ?",
            (page[0][1], page[-1][1]))}
        todo = [(i, at, name, seen) for i, at, name, seen in page
                if seen > existing.get((at, name), -1)]
        for start in range(0, len(todo), 128):
            yield todo[start:start+128], existing


def sync(source, dest, now=None, *, days=DAYS, limit=LIMIT):
    """No decryption. Close cache reads between batches, retry on next run."""
    now = time.time() if now is None else now
    since = now - 86400 * days
    copied = refreshed = 0
    if source.resolve() == dest.resolve() or (dest.exists() and dest.stat().st_nlink != 1):
        raise ValueError("Source and destination must differ")
    with closing(sqlite3.connect(dest, timeout=5)) as out:
        out.execute("PRAGMA trusted_schema=OFF")
        out.execute("PRAGMA synchronous=FULL")
        out.executescript("""
          PRAGMA auto_vacuum=FULL;
          CREATE TABLE IF NOT EXISTS frames (
            id INTEGER PRIMARY KEY, at REAL NOT NULL, last_seen REAL NOT NULL,
            display TEXT NOT NULL, is_primary INTEGER, x INTEGER,y INTEGER,w INTEGER,h INTEGER,
            pixels_w INTEGER,pixels_h INTEGER,size INTEGER,image BLOB NOT NULL, UNIQUE(at,display));
          CREATE INDEX IF NOT EXISTS archive_sync ON frames(at,display,last_seen);
        """)
        with out:
            _trim(out, now, days, limit)
        state = "cache-offline"
        if source.is_file():
            with closing(_reader(source)) as src:
                prefs = src.execute("SELECT enabled,rev FROM prefs WHERE id=1").fetchone()
                if prefs and prefs[0]:
                    state = "ok"
                    for batch, existing in _changes(src, out, since, now):
                        if src.execute("SELECT enabled,rev FROM prefs WHERE id=1").fetchone() != prefs:
                            state = "settings-changed"
                            break
                        if shutil.disk_usage(dest.parent).free < RESERVE:
                            state = "space"
                            break
                        with out:
                            for i,at,name,seen in batch:
                                if (at,name) in existing:
                                    out.execute("UPDATE frames SET last_seen=max(last_seen,?) "
                                                "WHERE at=? AND display=?", (seen,at,name))
                                    refreshed += 1
                                    continue
                                row = src.execute("SELECT "+COLUMNS+" FROM frames WHERE id=? AND at=? AND display=?",
                                                  (i,at,name)).fetchone()
                                if row is None:
                                    continue
                                if row[-2] != len(row[-1]) or not row[-1].startswith(SIGNATURE):
                                    raise ValueError("Invalid protected frame")
                                copied += out.execute("INSERT OR IGNORE INTO frames("+COLUMNS+") "
                                                      "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", row).rowcount
                            _trim(out, now, days, limit)
                else:
                    state = "disabled"
        total = out.execute("SELECT count(*) FROM frames").fetchone()[0]
    return dict(state=state, copied=copied, refreshed=refreshed, total=total, bytes=dest.stat().st_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("bind","sync","view","status"))
    parser.add_argument("--drive", type=Path)
    parser.add_argument("--volume")
    args = parser.parse_args()
    src = archive(load_config())
    if args.action == "bind":
        if not args.drive or not args.volume:
            parser.error("bind requires --drive and --volume")
        try:
            bind(src, args.drive, args.volume)
        except (OSError, ValueError) as exc:
            parser.error(f"Could not bind cache to the selected volume: {exc}")
    try:
        dest = target(src)
    except ValueError:
        parser.error("Invalid archive binding or marker. Check the existing archive before retrying.")
    except OSError:
        bound = (src.parent / "archive-target.json").is_file()
        if args.action == "view":
            parser.error("Archive is not connected" if bound else "Bind an archive volume first")
        result = {"state": "not-connected" if bound else "unbound"}
    else:
        if args.action == "view":
            from focusledger.services.screen_viewer import main as display
            if not dest.is_file():
                parser.error("Archive has not synced yet")
            return display(archive_path=dest)
        if args.action == "status" and not dest.is_file():
            result = {"state":"pending"}
        elif args.action == "status":
            with closing(_reader(dest)) as db:
                row = db.execute("SELECT count(*),count(distinct display),min(at),max(last_seen) FROM frames").fetchone()
                result = dict(state="ready",days=DAYS,limit_bytes=LIMIT,frames=row[0], displays=row[1], first=row[2],
                              last=row[3],bytes=dest.stat().st_size)
        else:
            result = sync(src,dest)
    import sys
    if sys.stdout is not None:
        print(json.dumps(result))


if __name__ == "__main__":
    main()
