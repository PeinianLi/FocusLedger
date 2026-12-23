"""Opt-in, local mailbox sensor. No login, sending, body or attachment storage."""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
from email.parser import BytesHeaderParser
from email.utils import parsedate_to_datetime
from pathlib import Path

from focusledger.services.footprints import PERIODS

MAX_HEADER = 128 * 1024
TABLE = """CREATE TABLE IF NOT EXISTS events(
    account TEXT NOT NULL,
    message_key TEXT NOT NULL,
    folder TEXT NOT NULL CHECK(folder IN ('inbox','sent','unknown')),
    message_utc TEXT NOT NULL,
    imported_utc TEXT NOT NULL,
    reply_header INTEGER NOT NULL,
    PRIMARY KEY (account, message_key)
) WITHOUT ROWID"""


LINKS = """CREATE TABLE IF NOT EXISTS outlook_links(
  account TEXT PRIMARY KEY, store_key TEXT NOT NULL UNIQUE, last_import TEXT
)"""


def initialize(db):
    db.execute(TABLE)
    db.execute("CREATE TABLE IF NOT EXISTS account_keys(account TEXT PRIMARY KEY, salt BLOB NOT NULL)")
    db.execute(LINKS)
    db.execute("CREATE TABLE IF NOT EXISTS mail_scans("
               "account TEXT PRIMARY KEY,at TEXT NOT NULL,state TEXT NOT NULL,days INTEGER NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS by_message_time ON events(message_utc)")


def validate_alias(alias: str):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", alias):
        raise ValueError("Use a lowercase account alias such as school, not an email address.")


def header_blocks(path: Path):
    """Single EML or conventional mbox (From_ separators, escaped From_ body lines).

    Stop at the EML header boundary. For mbox scan to the next separator with
    bounded reads, without interpreting body parts. Discard oversized headers.
    """
    mbox = path.suffix.lower() == ".mbox"
    if not path.is_file() or (not mbox and path.suffix.lower() != ".eml"):
        raise ValueError("Select an .eml or .mbox export, or a directory of .eml files")
    with path.open("rb") as f:
        block = None if mbox else bytearray()
        line_start = True
        found_separator = False
        while line := f.readline(MAX_HEADER + 1):
            boundary = mbox and line_start and line.startswith(b"From ")
            line_start = line.endswith(b"\n")
            if boundary:
                if block is not None:
                    yield None
                block = bytearray()
                found_separator = True
            elif block is not None:
                if line in (b"\n", b"\r\n"):
                    yield bytes(block)
                    if not mbox:
                        return
                    block = None
                elif len(block) + len(line) > MAX_HEADER:
                    yield None
                    if not mbox:
                        return
                    block = None
                else:
                    block.extend(line)
        if block is not None:
            yield bytes(block) or None
        if mbox and not found_separator:
            raise ValueError("No mbox separator found")


def extract(raw, salt):
    """A Date header is declared message time, never proof of reading or attendance."""
    if not raw:
        return None
    try:
        headers = BytesHeaderParser().parsebytes(raw)
        if len(headers.get_all("Date", [])) != 1 or len(headers.get_all("Message-ID", [])) > 1:
            return None
        stamp = parsedate_to_datetime(headers["Date"])
        if stamp.tzinfo is None:
            return None
        stamp = stamp.astimezone(timezone.utc)
        mid = (headers.get("Message-ID") or "").strip()
        token = b"id:" + mid.encode() if mid else b"headers:" + raw
        key = hashlib.blake2b(token, key=salt, digest_size=24).hexdigest()
        return key, stamp.isoformat(), int(bool(headers.get("In-Reply-To") or headers.get("References")))
    except (TypeError, ValueError, OverflowError, UnicodeError, IndexError):
        return None


def ingest(db_path: Path, alias: str, path: Path, folder="unknown", *, preview=False):
    validate_alias(alias)
    if folder not in ("inbox", "sent", "unknown"):
        raise ValueError("Expected inbox, sent or unknown")
    paths = [path]
    if path.is_dir():
        paths = sorted(p for p in path.iterdir() if p.suffix.lower() == ".eml" and p.is_file()
                       and not p.is_symlink())
        if not paths:
            raise ValueError("No .eml files directly inside the directory")
    if not preview:
        db_path.parent.mkdir(parents=True, exist_ok=True)
    result = {"preview": preview, "added": 0, "duplicates": 0, "skipped": 0}
    with closing(sqlite3.connect(":memory:" if preview else db_path)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        initialize(db)
        if db.execute("SELECT 1 FROM outlook_links WHERE account=?", (alias,)).fetchone():
            raise ValueError("Choose a separate alias for local exports.")
        db.execute("INSERT OR IGNORE INTO account_keys VALUES(?,?)", (alias, os.urandom(32)))
        salt = db.execute("SELECT salt FROM account_keys WHERE account=?", (alias,)).fetchone()[0]
        now = datetime.now(timezone.utc).isoformat()
        for source in paths:
            for raw in header_blocks(source):
                record = extract(raw, salt)
                if not record:
                    result["skipped"] += 1
                    continue
                key, at, reply = record
                added = db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)",
                                   (alias, key, folder, at, now, reply)).rowcount
                result["added" if added else "duplicates"] += 1
    return result


def forget(db_path, alias):
    validate_alias(alias)
    if not db_path.is_file():
        return 0
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        initialize(db)
        db.execute("DELETE FROM mail_scans WHERE account=?", (alias,))
        db.execute("DELETE FROM outlook_links WHERE account=?", (alias,))
        removed = db.execute("DELETE FROM events WHERE account=?", (alias,)).rowcount
        db.execute("DELETE FROM account_keys WHERE account=?", (alias,))
        return removed


def brief(db_path: Path, alias: str, days=28, *, as_of: datetime | None = None):
    """Only events already ingested by the cutoff can be used for prospective comparisons."""
    validate_alias(alias)
    if not 1 <= days <= 366:
        raise ValueError("days must be between 1 and 366")
    if not db_path.is_file():
        raise ValueError("No mailbox exports have been imported")
    end = as_of or datetime.now(timezone.utc)
    if end.tzinfo is None:
        raise ValueError("Timezone required")
    end = end.astimezone(timezone.utc)
    start = end - timedelta(days=days)
    totals, periods, dates = Counter(), Counter(), set()
    replies = 0
    known_replies = True
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        for folder, timestamp, reply in db.execute(
            "SELECT folder,message_utc,reply_header FROM events WHERE account=? "
            "AND message_utc>=? AND message_utc<? AND imported_utc<?",
            (alias, start.isoformat(), end.isoformat(), end.isoformat())
        ):
            totals[folder] += 1
            if folder == "sent":
                moment = datetime.fromisoformat(timestamp).astimezone()
                periods[PERIODS[moment.hour // 6]] += 1
                dates.add(moment.date())
                if reply < 0:
                    known_replies = False
                else:
                    replies += reply
    return {"days": days, "message_counts": dict(totals), "sent_days": len(dates),
            "sent_by_local_period": dict(periods), "sent_with_reply_headers": replies if known_replies else None}


def dashboard(path: Path, days: int, *, now: datetime | None = None, totals_only=False):
    """Local calendar buckets in one read transaction. No Outlook or message identifiers in the result."""
    if days not in (1, 7, 14, 28, 90):
        raise ValueError("Unsupported date range")
    end = now or datetime.now(timezone.utc)
    if end.tzinfo is None:
        raise ValueError("Timezone required")
    today = end.astimezone().date()
    first = today - timedelta(days=days - 1)
    start = datetime.combine(first, datetime.min.time()).astimezone(timezone.utc)
    calendar = [(first + timedelta(days=i)).isoformat() for i in range(days)]
    result = {"dates": calendar, "accounts": [], "totals": {"inbox": 0, "sent": 0, "unknown": 0},
              "account_count": 0, "linked_count": 0, "synced_today": 0, "last_read": None}
    if not path.is_file():
        return result
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "account_keys" not in tables:
            return result
        scans = {}
        if "mail_scans" in tables:
            scans = {a: dict(at=at, state=state, days=n) for a, at, state, n in db.execute(
                "SELECT account,at,state,days FROM mail_scans")}
        links = dict(db.execute("SELECT account,last_import FROM outlook_links")) if "outlook_links" in tables else {}
        # One fresh mailbox must not hide a stale, failed or never-read sibling.
        # Count completed reads of the local cache, not delivery on the mail server.
        reads = []
        for alias, stamp in links.items():
            if not stamp:
                continue
            try:
                when = datetime.fromisoformat(stamp)
            except (TypeError, ValueError):
                continue
            if when.tzinfo is None or when > end:
                continue
            reads.append(when)
            scan = scans.get(alias)
            if (when.astimezone().date() == today and scan
                    and scan["state"] == "read" and scan["at"] == stamp):
                result["synced_today"] += 1
        result.update(linked_count=len(links), last_read=max(reads).isoformat() if reads else None)
        accounts = {}
        for (alias,) in db.execute("SELECT account FROM account_keys ORDER BY account"):
            accounts[alias] = dict(alias=alias, linked=alias in links, last_read=links.get(alias),
                                   last_scan=scans.get(alias),
                                   periods=[dict(inbox=0, sent=0, unknown=0) for _ in range(4)],
                                   daily=[dict(inbox=0, sent=0, unknown=0)
                                                                   for _ in calendar])
        result["account_count"] = len(accounts)
        if not totals_only:
            result["accounts"] = list(accounts.values())
        for alias, folder, stamp in db.execute(
                "SELECT account,folder,message_utc FROM events WHERE message_utc >= ? AND message_utc <= ? "
                "AND imported_utc <= ?", (start.isoformat(), end.astimezone(timezone.utc).isoformat(),
                                          end.astimezone(timezone.utc).isoformat())):
            if alias not in accounts:
                continue
            local = datetime.fromisoformat(stamp).astimezone()
            index = (local.date() - first).days
            if 0 <= index < days:
                accounts[alias]["daily"][index][folder] += 1
                accounts[alias]["periods"][local.hour // 6][folder] += 1
                result["totals"][folder] += 1
    return result
