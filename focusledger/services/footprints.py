"""Desktop footprint benchmark. Live ledger -> fixed, title-free daily statistics."""
from __future__ import annotations

import sqlite3
from collections import Counter
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache

import numpy as np

from focusledger.services import activity, classify
from focusledger.services.attention import AttentionPolicy
from focusledger.services.mcp import open_read_only

PERIODS = ("night", "morning", "afternoon", "evening")
FAMILIES = ("browser", "dev", "assistant", "chat", "office", "media", "games", "other")
HISTORY_DAYS = 28
MIN_HISTORY = 7
MIN_COVERAGE = 240
MIN_EFFECTIVE = 60


@lru_cache(maxsize=512)
def family(process):
    name = (process or "").casefold().strip()
    if name in classify.BROWSER_PROCESSES or name.removesuffix(".exe") in classify.BROWSER_PROCESSES:
        return "browser"
    # Only stable program rules. Never use learned mappings or later user feedback.
    return {
        classify.PRODUCTIVE_CORE: "dev", classify.NEUTRAL_EDUCATIONAL: "assistant",
        classify.COMMUNICATION: "chat", classify.SOCIAL: "chat", classify.ADMIN: "office",
        classify.ENTERTAINMENT: "media", classify.GAMING: "games",
    }.get(classify.classify(name, None).category, "other")


def mask_columns(action, table, column, *unused):
    # SQL NULL before the value reaches Python, even inside day_segments().
    if action == sqlite3.SQLITE_READ and column in {
        "window_title", "executable_path", "window_handle", "process_id", "label"
    }:
        return sqlite3.SQLITE_IGNORE
    return sqlite3.SQLITE_OK


def masked_row(cursor, values):
    # With SQLITE_IGNORE some SQLite builds name masked fields "r.window_title".
    if any("." in field[0] for field in cursor.description):
        return {key[0].split(".")[-1]: value for key, value in zip(cursor.description, values)}
    return sqlite3.Row(cursor, values)


def dominant(counts):
    # Stable tie-breaker, independent of dictionary insertion order.
    return min(counts, key=lambda key: (-counts[key], key))


def summarize(day, apps, attention):
    """Match the foreground and attention streams at one-second resolution.

    Skip ambiguous days rather than interpreting duplicate writers as more time.
    Clip old archives that extend beyond the requested local calendar day.
    """
    if not apps or not attention:
        return None, "missing_stream"
    if len({s["device_id"] for s in apps + attention}) != 1:
        return None, "multi_device"
    offsets = {datetime.fromisoformat(str(s[key])).utcoffset()
               for s in apps for key in ("started_at", "ended_at")}
    if None in offsets or len(offsets) != 1:
        return None, "ambiguous_offset"
    origin = datetime.combine(day, time.min, timezone(offsets.pop())).timestamp()
    app = np.full(86400, -1, dtype=np.int8)
    weight = np.full(86400, -1.0)
    conflict = np.zeros(86400, dtype=bool)
    for stream, target in ((apps, app), (attention, weight)):
        for s in stream:
            start, end = (datetime.fromisoformat(str(s[key])) for key in ("started_at", "ended_at"))
            if start.tzinfo is None or end.tzinfo is None:
                return None, "ambiguous_offset"
            i, j = max(0, round(start.timestamp()-origin)), min(86400, round(end.timestamp()-origin))
            if i >= j:
                continue
            if target is app:
                value = FAMILIES.index(family(s["process_name"]))
            elif s["attention_state"] == "unknown":
                continue
            else:
                value = float(s["attention_weight"])
                if not 0 <= value <= 1:
                    return None, "bad_weight"
            prev = target[i:j]
            conflict[i:j] |= (prev >= 0) & (prev != value)
            target[i:j] = value
    valid = (app >= 0) & (weight >= 0) & ~conflict
    coverage = int(valid.sum()) // 60
    if coverage < MIN_COVERAGE:
        return None, "low_coverage"
    weight[~valid] = 0
    if weight.sum() < MIN_EFFECTIVE * 60:
        return None, "low_activity"
    periods = {p: round(float(v.sum())/60) for p, v in zip(PERIODS, np.split(weight, 4))}
    families = {s: round(float(weight[app == i].sum())/60) for i, s in enumerate(FAMILIES)}
    return dict(day=day.isoformat(), coverage=coverage, minutes=round(float(weight.sum())/60),
                periods=periods, families=families, conflicting_seconds=int(conflict.sum())), None


def snapshot(cfg, before: date):
    policy = AttentionPolicy.from_config(cfg)
    rows, skipped = [], Counter()
    with closing(open_read_only(cfg.database_path)) as conn:
        conn.row_factory = masked_row
        conn.set_authorizer(mask_columns)
        conn.execute("BEGIN")
        dates = [date.fromisoformat(r[0]) for r in conn.execute(
            "SELECT local_date FROM raw_activity_events UNION SELECT local_date FROM activity_segments "
            "ORDER BY 1") if r[0] and r[0] < before.isoformat()]
        for day in dates:
            stats, reason = summarize(day, *activity.day_segments(conn, day, policy))
            if stats:
                rows.append(stats)
            else:
                skipped[reason] += 1
    if not dates:
        raise ValueError("No completed days before cutoff")
    coverage = dict(first=dates[0].isoformat(), last=dates[-1].isoformat(), before=before.isoformat(),
                    observed=len(dates), missing=(dates[-1]-dates[0]).days+1-len(dates),
                    eligible=len(rows), excluded=dict(skipped),
                    conflicts_removed=sum(x["conflicting_seconds"] for x in rows))
    return rows, coverage


def labels(row):
    return {"peak": dominant(row["periods"]), "family": dominant(row["families"]),
            "volume": "short" if row["minutes"] < 180 else "medium" if row["minutes"] < 360 else "long",
            "dev30": "yes" if row["families"]["dev"] >= 30 else "no"}


def folds(rows):
    """An independent prediction at each cutoff. Past evaluated days can become history."""
    for i, target in enumerate(rows):
        cutoff = date.fromisoformat(target["day"])
        earlier = cutoff - timedelta(days=HISTORY_DAYS)
        prior = [d for d in rows[:i] if earlier.isoformat() <= d["day"] < target["day"]]
        if len(prior) < MIN_HISTORY:
            continue
        history = []
        for row in prior:
            day = date.fromisoformat(row["day"])
            history.append(dict(age=(cutoff-day).days, weekday=day.weekday(), **labels(row)))
        yield {"id": target["day"], "weekday": cutoff.weekday(), "history": history}, labels(target)
