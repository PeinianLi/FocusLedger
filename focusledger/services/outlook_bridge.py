"""Read-only bridge for user-selected delivery stores in *running* classic Outlook.

No COM object is created on import, startup or during ordinary desktop collection.
A missing/locked store never causes an automatic login or account substitution.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from focusledger.services import mail_sensor as sensor

FOLDERS = (("inbox", 6, "ReceivedTime"), ("sent", 5, "SentOn"))
MAX_ROWS = 10000


def running_application(client, window):
    """Attach only on explicit requests. A new classic client may not have registered in the ROT yet."""
    try:
        return client.GetActiveObject("Outlook.Application")
    except Exception:
        if not window.FindWindow("rctrl_renwnd32", None):
            raise
        return client.Dispatch("Outlook.Application")


def active_session():
    if os.name != "nt":
        raise ValueError("Outlook bridge requires Windows and classic Outlook")
    try:
        import win32gui
        from win32com import client
        return running_application(client, win32gui).Session
    except Exception:
        raise ValueError("Open classic Outlook and complete sign-in first. New Outlook lacks this API.") from None


def stores(session):
    """Prefer delivery stores. Recently added IMAP accounts may appear in Stores first."""
    try:
        accounts = session.Accounts
        count = accounts.Count
    except Exception:
        raise ValueError("Outlook account list unavailable. Check the running classic client.") from None
    found = {}
    unavailable = 0
    for i in range(1, count + 1):
        try:
            account = accounts.Item(i)
            store = account.DeliveryStore
            raw = store.StoreID
            if not raw:
                raise ValueError("Missing store id")
            key = hashlib.sha256(raw.encode()).hexdigest()
            if key in found:
                # Multiple accounts sharing a delivery store cannot be isolated.
                found[key] = None
            else:
                found[key] = (account.DisplayName, store)
        except Exception:
            unavailable += 1
    # Classic Outlook can expose new Gmail/QQ stores before Accounts refreshes.
    # Never substitute a shared account, Exchange archive, PST or public folder.
    # Discovery does not open closed stores or enumerate any mail items.
    try:
        mounted = session.Stores
        total = mounted.Count
    except Exception:
        total = 0
    for i in range(1, total + 1):
        try:
            store = mounted.Item(i)
            if not store.IsOpen or store.ExchangeStoreType != 3:  # olNotExchange
                continue
            if store.IsDataFileStore or store.FilePath or not store.StoreID:
                continue
            key = hashlib.sha256(store.StoreID.encode()).hexdigest()
            if key in found:
                continue
            label = store.DisplayName.strip()
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", label):
                continue
            found[key] = (label, store)
        except Exception:
            unavailable += 1
    eligible = {key: value for key, value in found.items() if value is not None}
    return eligible, unavailable + len(found) - len(eligible)


def available():
    matches, skipped = stores(active_session())
    return {"stores": [{"code": k[:16], "display": v[0]} for k, v in matches.items()],
            "unavailable_or_shared": skipped}


def link(path, alias, code):
    sensor.validate_alias(alias)
    matches, _ = stores(active_session())
    keys = [key for key in matches if key[:16] == code]
    if len(keys) != 1:
        raise ValueError("Choose one exact code from mail outlook-list")
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        sensor.initialize(db)
        if db.execute("SELECT 1 FROM account_keys WHERE account=?", (alias,)).fetchone():
            raise ValueError("Alias already in use. Choose another or explicitly forget it first.")
        try:
            db.execute("INSERT INTO outlook_links(account,store_key) VALUES (?,?)", (alias, keys[0]))
        except sqlite3.IntegrityError:
            raise ValueError("This Outlook store is already linked") from None
        db.execute("INSERT INTO account_keys VALUES(?,?)", (alias, os.urandom(32)))
    return {"account": alias, "linked": True, "synced": False}


def selected_rows(store, folder, number, field, start, now, salt):
    source = store.GetDefaultFolder(number)
    if source.StoreID != store.StoreID:
        raise ValueError("Folder does not belong to the selected store")
    table = source.GetTable()
    table.Columns.RemoveAll()
    for prop in ("EntryID", "MessageClass", field):
        table.Columns.Add(prop)
    table.Sort(field, True)
    seen, records = 0, []
    while not table.EndOfTable and seen < MAX_ROWS:
        batch = table.GetArray(min(200, MAX_ROWS - seen))
        if not batch:
            break
        # VBA documents (column, row), but pywin32 returns rows of three.
        # A 3x3 batch needs the timestamp column to resolve the orientation.
        widths = {len(part) for part in batch}
        if widths == {3} and (len(batch) != 3 or not isinstance(batch[2][0], datetime)):
            rows = batch
        elif len(batch) == 3 and len(widths) == 1:
            if not batch[0]:
                break
            rows = zip(*batch)
        else:
            raise ValueError("Unexpected Outlook table layout")
        for entry_id, kind, stamp in rows:
            seen += 1
            if not entry_id or not isinstance(stamp, datetime) or not str(kind).startswith("IPM.Note"):
                continue
            # Built-in Outlook date columns represent the workstation's wall time.
            at = stamp.replace(tzinfo=None).astimezone(timezone.utc)
            if at < start:
                return records, False, False
            if at > now:
                continue
            key = hashlib.blake2b(entry_id.encode(), key=salt, digest_size=24).hexdigest()
            records.append((key, folder, at.isoformat()))
    return records, bool(not table.EndOfTable), seen == 0


def sync(path, days=28, alias=None):
    if alias is not None:
        sensor.validate_alias(alias)
    if not path.is_file() or not 1 <= days <= 366:
        raise ValueError("Link an Outlook account first and choose 1..366 days")
    with closing(sqlite3.connect(path)) as db:
        sensor.initialize(db)
        links = [r for r in db.execute("SELECT account,store_key,salt FROM outlook_links "
                                       "JOIN account_keys USING(account) ORDER BY account")
                 if alias is None or r[0] == alias]
        if not links:
            raise ValueError("No matching linked account")
        now = datetime.now(timezone.utc)

        def record_scan(name, key, salt, state):
            with db:
                db.execute("INSERT OR REPLACE INTO mail_scans(account,at,state,days) "
                           "SELECT account,?,?,? FROM outlook_links JOIN account_keys USING(account) "
                           "WHERE account=? AND store_key=? AND salt=?",
                           (now.isoformat(), state, days, name, key, salt))

        try:
            active, _ = stores(active_session())
        except ValueError:
            for name, key, salt in links:
                record_scan(name, key, salt, "unavailable")
            raise
        start = now - timedelta(days=days)
        report = {}
        for name, key, salt in links:
            if key not in active:
                report[name] = {"state": "unavailable"}
                record_scan(name, key, salt, "unavailable")
                continue
            status, count, failed, limited, empty = {}, 0, [], [], []
            for folder, number, field in FOLDERS:
                try:
                    records, capped, no_items = selected_rows(active[key][1], folder, number, field, start, now, salt)
                except Exception:
                    failed.append(folder)
                    continue
                if no_items:
                    empty.append(folder)
                if capped:
                    limited.append(folder)
                with db:
                    if not db.execute("SELECT 1 FROM outlook_links JOIN account_keys USING(account) "
                                      "WHERE account=? AND store_key=? AND salt=?", (name, key, salt)).fetchone():
                        raise ValueError("Account changed during synchronization")
                    for msg, direction, at in records:
                        count += db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?)",
                                            (name, msg, direction, at, now.isoformat(), -1)).rowcount
            if not failed and not limited:
                with db:
                    db.execute("UPDATE outlook_links SET last_import=? WHERE account=? AND store_key=?",
                               (now.isoformat(), name, key))
            state = ("unavailable" if len(failed) == len(FOLDERS) else "partial" if failed or limited
                     else "empty_cache" if len(empty) == len(FOLDERS) else "read")
            status.update(state=state, added=count, unavailable_folders=failed, capped_folders=limited,
                          empty_folders=empty)
            record_scan(name, key, salt, status["state"])
            report[name] = status
        return report


def overview(path, days=28):
    if not 1 <= days <= 366:
        raise ValueError("days must be between 1 and 366")
    if not path.is_file():
        return {"accounts": {}, "combined_counts": {}}
    from collections import Counter

    combined, result = Counter(), {}
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT k.account,l.store_key IS NOT NULL,l.last_import FROM account_keys k "
                          "LEFT JOIN outlook_links l USING(account) ORDER BY k.account").fetchall()
    for alias, linked, last in rows:
        stats = sensor.brief(path, alias, days)
        if linked:
            stats["sent_with_reply_headers"] = None
        result[alias] = dict(source="classic_outlook" if linked else "export",
                             last_complete_outlook_read_utc=last, **stats)
        combined.update(stats["message_counts"])
    return {"accounts": result, "combined_counts": dict(combined)}
