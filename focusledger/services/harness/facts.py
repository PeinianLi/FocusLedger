"""Per-request ledger, time ranges and activity calculations."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from datetime import time as day_time
from sqlite3 import Connection

from focusledger.services.activity import day_segments
from focusledger.services.attention import AttentionPolicy
from focusledger.services.changes import Proposal
from focusledger.services.classify import (
    UNKNOWN,
    attach_attention_weight,
    classify_segments,
    load_rule_context,
)
from focusledger.services.mcp_privacy import OTHER_SITE, Privacy

UNKNOWN_APP = "(unknown)"
FOCUS_BLOCK_MINUTES = 25
MAX_RANGE_DAYS = 92


class ToolError(ValueError):
    """Bad tool arguments; the message goes back to the model so it can retry."""


# --------------------------------------------------------------------------
# per-run data access
# --------------------------------------------------------------------------
@dataclass
class DayFacts:
    date: str
    activity: list[dict[str, object]]
    attention: list[dict[str, object]]
    # When set, only these sites are named; the rest are counted together as
    # OTHER_SITE. A site outside the built-in list was read out of a window
    # title, so naming it would hand over a piece of that title.
    public_sites: frozenset[str] | None = None
    privacy: Privacy | None = None

    def visible_name(self, key, name):
        if self.privacy:
            return self.privacy.name(key, name)
        if key == "site" and self.public_sites is not None and name not in self.public_sites:
            return OTHER_SITE
        return name

    @property
    def recorded_seconds(self) -> float:
        return sum(_seconds(s) for s in self.activity)

    @property
    def attention_tracked(self) -> bool:
        return any(s.get("attention_state") != UNKNOWN for s in self.attention)

    @property
    def effective_seconds(self) -> float:
        return sum(_seconds(s) * float(s.get("attention_weight") or 0.0) for s in self.attention)

    def state_seconds(self) -> Counter:
        totals: Counter = Counter()
        for segment in self.attention:
            totals[str(segment.get("attention_state"))] += _seconds(segment)
        return totals

    def totals_by(self, key: str) -> dict[str, list[float]]:
        """``{name: [foreground_seconds, effective_seconds]}`` grouped by ``key``."""
        totals: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
        for segment in self.activity:
            name = segment.get(key)
            if not name:
                continue
            # A site is inferred from the window title, including for blocked apps.
            if key == "site" and self.privacy and self.privacy.blocks_window(segment):
                name = OTHER_SITE
            else:
                name = self.visible_name(key, name)
            seconds = _seconds(segment)
            totals[str(name)][0] += seconds
            totals[str(name)][1] += seconds * float(segment.get("attention_weight") or 0.0)
        return totals


def tracked_dates(conn: Connection) -> list[str]:
    """Every local date with recorded activity, raw or archived, oldest first."""
    rows = conn.execute(
        """
        SELECT local_date FROM activity_segments
        UNION
        SELECT local_date FROM raw_activity_events
        ORDER BY 1
        """
    ).fetchall()
    return [str(row[0]) for row in rows if row[0]]


class Ledger:
    """Tracked data for one analysis run; each day is computed at most once."""

    def __init__(self, conn: Connection, config,
                 public_sites: frozenset[str] | None = None, *, privacy: Privacy | None = None,
                 max_days: int = 0) -> None:
        self.conn = conn
        self.config = config
        self.public_sites = public_sites
        self.privacy = privacy
        self.max_days = privacy.max_days if privacy else max_days
        self.policy = AttentionPolicy.from_config(config)
        self._rules = load_rule_context(conn)
        self._days: dict[str, DayFacts] = {}
        self._dates: list[str] | None = None
        # Changes the model proposed in this run; none is written until approved.
        self.proposals: list[Proposal] = []

    def tracked_dates(self) -> list[str]:
        if self._dates is None:
            self._dates = tracked_dates(self.conn)
            if self.max_days:
                self._dates = self._dates[-self.max_days:]
        return self._dates

    def dates_between(self, start: str, end: str) -> list[str]:
        return [d for d in self.tracked_dates() if start <= d <= end]

    def day(self, day: str) -> DayFacts:
        if day not in self._days:
            activity, attention = day_segments(self.conn, date.fromisoformat(day), self.policy)
            classified = classify_segments(activity, self._rules)
            attach_attention_weight(classified, attention)
            self._days[day] = DayFacts(day, classified, attention, self.public_sites, self.privacy)
        return self._days[day]

    def attention_tracked_from(self) -> str | None:
        dates = self.tracked_dates() if self.max_days else []
        first_visible = dates[0] if dates else ""
        row = self.conn.execute(
            """
            SELECT MIN(d) FROM (
                SELECT MIN(local_date) AS d FROM attention_segments
                WHERE attention_state != 'unknown' AND local_date >= ?
                  AND (? = 0 OR local_date IN (
                      SELECT local_date FROM activity_segments UNION SELECT local_date FROM raw_activity_events
                  ))
                UNION ALL
                SELECT MIN(local_date) FROM raw_activity_events
                WHERE idle_seconds IS NOT NULL AND local_date >= ?
            )
            """, (first_visible, bool(self.max_days), first_visible)
        ).fetchone()
        return str(row[0]) if row and row[0] else None


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _range_stats(ledger: Ledger, start: str, end: str) -> dict[str, object]:
    dates = ledger.dates_between(start, end)
    if not dates:
        raise ToolError(
            f"no tracked days between {start} and {end}; tracked dates run from "
            f"{_bounds(ledger)}"
        )
    if len(dates) > MAX_RANGE_DAYS:
        raise ToolError(f"range has {len(dates)} tracked days; use at most {MAX_RANGE_DAYS}")
    recorded = effective = 0.0
    attention_days = 0
    categories: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    apps: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    daily_effective: list[tuple[str, float]] = []
    for day in dates:
        facts = ledger.day(day)
        recorded += facts.recorded_seconds
        if facts.attention_tracked:
            attention_days += 1
            effective += facts.effective_seconds
            daily_effective.append((day, facts.effective_seconds))
        for name, (fg, eff) in facts.totals_by("category").items():
            categories[name][0] += fg
            categories[name][1] += eff
        for name, (fg, eff) in facts.totals_by("process_name").items():
            apps[name][0] += fg
            apps[name][1] += eff
    days = len(dates)
    daily_effective.sort(key=lambda item: item[1])
    stats: dict[str, object] = {
        "start": start,
        "end": end,
        "tracked_days": days,
        "days_with_attention_data": attention_days,
        "untracked_ranges": _gaps(dates, start, end),
        "recorded_hours": _h(recorded),
        "recorded_hours_per_day": _h(recorded / days),
        "effective_hours": _h(effective) if attention_days else None,
        "effective_hours_per_day": _h(effective / attention_days) if attention_days else None,
        "categories": [
            {
                "category": name,
                "hours": _h(fg),
                "hours_per_day": _h(fg / days),
                "effective_hours": _h(eff),
                "share_of_recorded_pct": _pct(fg, recorded),
            }
            for name, (fg, eff) in _top(categories, 9)
        ],
        "top_apps": [
            {"app": name, "hours": _h(fg), "effective_hours": _h(eff)}
            for name, (fg, eff) in _top(apps, 10, skip=UNKNOWN_APP)
        ],
        "locked_or_system_hours": _h(apps.get(UNKNOWN_APP, [0.0])[0]),
    }
    if daily_effective:
        stats["most_effective_day"] = {
            "date": daily_effective[-1][0], "effective_hours": _h(daily_effective[-1][1])
        }
        stats["least_effective_day"] = {
            "date": daily_effective[0][0], "effective_hours": _h(daily_effective[0][1])
        }
    return stats


def _brief(stats: dict[str, object]) -> dict[str, object]:
    keep = ("start", "end", "tracked_days", "days_with_attention_data", "recorded_hours",
            "recorded_hours_per_day", "effective_hours", "effective_hours_per_day")
    brief = {key: stats[key] for key in keep}
    brief["categories"] = stats["categories"]
    brief["top_apps"] = stats["top_apps"][:5]  # type: ignore[index]
    return brief


def _delta(before: object, after: object) -> dict[str, object] | None:
    if before is None or after is None:
        return None
    before, after = float(before), float(after)
    change = {"hours": round(after - before, 1)}
    if before:
        change["pct"] = round((after - before) / before * 100, 1)
    return change


def _focus_blocks(facts: DayFacts) -> list[dict[str, object]]:
    """Stretches of 25+ minutes of active or low-activity attention, longest first."""
    blocks: list[list[dict[str, object]]] = []
    for segment in facts.attention:
        if _seconds(segment) <= 0:
            continue
        engaged = float(segment.get("attention_weight") or 0.0) >= 0.5
        if not engaged:
            blocks.append([])
            continue
        if blocks and blocks[-1] and _gap_seconds(blocks[-1][-1]["ended_at"],
                                                  segment["started_at"]) <= 60:
            blocks[-1].append(segment)
        else:
            blocks.append([segment])
    found = []
    for block in blocks:
        if not block:
            continue
        seconds = sum(_seconds(s) for s in block)
        if seconds < FOCUS_BLOCK_MINUTES * 60:
            continue
        start, end = _utc(block[0]["started_at"]), _utc(block[-1]["ended_at"])
        apps: Counter = Counter()
        for segment in facts.activity:
            if segment.get("process_name") == UNKNOWN_APP:
                continue
            shared = (min(end, _utc(segment["ended_at"]))
                      - max(start, _utc(segment["started_at"]))).total_seconds()
            if shared > 0:
                apps[str(facts.visible_name("process_name", segment.get("process_name")))] += shared
        item = {
            "start": _clock(block[0]["started_at"]),
            "end": _clock(block[-1]["ended_at"]),
            "minutes": round(seconds / 60),
            "main_app": apps.most_common(1)[0][0] if apps else None,
        }
        # Foreground overlap, not credit for the whole attention block. Never
        # export this finer-grained breakdown over a public MCP connection.
        if facts.privacy is None and facts.public_sites is None:
            item["app_minutes"] = [
                {"app": name, "minutes": round(value / 60, 1)}
                for name, value in apps.most_common(5)
            ]
        found.append(item)
    found.sort(key=lambda b: b["minutes"], reverse=True)
    return found[:5]


def _day_zone(facts: DayFacts) -> tzinfo:
    """The UTC offset the day was recorded in, or this machine's own."""
    for segment in [*facts.activity, *facts.attention]:
        zone = datetime.fromisoformat(str(segment["started_at"])).tzinfo
        if zone is not None:
            return zone
    return datetime.now().astimezone().tzinfo  # type: ignore[return-value]


def _day_span(facts: DayFacts) -> tuple[datetime, datetime, tzinfo] | None:
    segments = [*facts.activity, *facts.attention]
    if not segments:
        return None
    start = min(_utc(s.get("started_at_utc") or s["started_at"]) for s in segments)
    end = max(_utc(s.get("ended_at_utc") or s["ended_at"]) for s in segments)
    return start, end + timedelta(seconds=1), _day_zone(facts)


def _app_ranges(facts: DayFacts, app: str) -> list[tuple[datetime, datetime]]:
    """Every stretch ``app`` was in front, joining stretches under 2 minutes apart."""
    wanted = app.lower()
    ranges: list[list[datetime]] = []
    for segment in facts.activity:
        if str(segment.get("process_name") or "").lower() != wanted:
            continue
        start = _utc(segment.get("started_at_utc") or segment["started_at"])
        end = _utc(segment.get("ended_at_utc") or segment["ended_at"])
        if ranges and (start - ranges[-1][1]).total_seconds() <= 120:
            ranges[-1][1] = max(ranges[-1][1], end)
        else:
            ranges.append([start, end])
    return [(start, end) for start, end in ranges if end > start]


def _clock_range(facts: DayFacts, day: str, args: dict[str, object]) -> tuple[datetime, datetime]:
    start_text = str(args.get("start_time") or "").strip()
    end_text = str(args.get("end_time") or "").strip()
    if not start_text or not end_text:
        raise ToolError("give app, or both start_time and end_time as HH:MM")
    zone = _day_zone(facts)
    start, end = _local_time(day, start_text, zone), _local_time(day, end_text, zone)
    if end <= start:
        end += timedelta(days=1)
    return start, end


def _local_time(day: str, text: str, zone: tzinfo) -> datetime:
    match = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not match:
        raise ToolError(f"time must be HH:MM, got {text!r}")
    hour, minute = int(match.group(1)), int(match.group(2))
    base = date.fromisoformat(day)
    if (hour, minute) == (24, 0):
        return datetime.combine(base + timedelta(days=1), day_time.min, tzinfo=zone)
    if hour > 23 or minute > 59:
        raise ToolError(f"time must be HH:MM, got {text!r}")
    return datetime.combine(base, day_time(hour, minute), tzinfo=zone)


def _absence_preview(facts: DayFacts, ranges: list[tuple[datetime, datetime]]) -> dict[str, object]:
    """What marking ``ranges`` as away would change on this day."""
    def shared(segment: dict[str, object]) -> float:
        start = _utc(segment.get("started_at_utc") or segment["started_at"])
        end = _utc(segment.get("ended_at_utc") or segment["ended_at"])
        return sum(max(0.0, (min(end, e) - max(start, s)).total_seconds()) for s, e in ranges)

    removed = sum(
        shared(segment) * float(segment.get("attention_weight") or 0.0)
        for segment in facts.attention
        if float(segment.get("attention_weight") or 0.0) > 0
    )
    apps: Counter = Counter()
    for segment in facts.activity:
        apps[str(segment.get("process_name") or UNKNOWN_APP)] += shared(segment)
    zone = _day_zone(facts)
    before = facts.effective_seconds
    return {
        "date": facts.date,
        "stretches": len(ranges),
        "from": _clock(min(s for s, _ in ranges).astimezone(zone).isoformat()),
        "to": _clock(max(e for _, e in ranges).astimezone(zone).isoformat()),
        "marked_hours": _h(sum((e - s).total_seconds() for s, e in ranges)),
        "effective_hours_before": _h(before) if facts.attention_tracked else None,
        "effective_hours_after": _h(max(0.0, before - removed)) if facts.attention_tracked else None,
        # Under 3 minutes would show as 0.0 h.
        "app_hours_inside": [
            {"app": name, "hours": _h(seconds)} for name, seconds in apps.most_common(5) if seconds >= 180
        ],
    }


def _matches_scope(segment: dict[str, object], scope: str, pattern: str) -> bool:
    if scope == "process":
        return str(segment.get("process_name") or "").lower() == pattern
    if scope == "site":
        site = str(segment.get("site") or "")
        return site == pattern or site.endswith("." + pattern)
    return pattern in str(segment.get("window_title") or "").lower()


def _split_by_hour(segment: dict[str, object]):
    start = datetime.fromisoformat(str(segment["started_at"]))
    end = datetime.fromisoformat(str(segment["ended_at"]))
    if start.tzinfo and end.tzinfo:
        end = end.astimezone(start.tzinfo)
    cursor = start
    while cursor < end:
        boundary = cursor.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        stop = min(boundary, end)
        yield cursor.hour, (stop - cursor).total_seconds()
        cursor = stop


def _dominant(segments, key, value, visible_name) -> dict[str, str]:
    weights: dict[str, Counter] = defaultdict(Counter)
    for segment in segments:
        if segment.get(key):
            weights[str(visible_name(key, segment[key]))][str(segment.get(value))] += _seconds(segment)
    return {name: counter.most_common(1)[0][0] for name, counter in weights.items()}


def _top(totals: dict[str, list[float]], limit: int, skip: str | None = None):
    items = [(name, pair) for name, pair in totals.items() if name != skip and pair[0] >= 60]
    items.sort(key=lambda item: item[1][0], reverse=True)
    return items[:limit]


def _first(items) -> str | None:
    return items[0][0] if items else None


def _gaps(dates: list[str], start: str | None = None, end: str | None = None) -> list[str]:
    """Untracked stretches as ``first..last`` strings."""
    if not dates:
        return []
    first = date.fromisoformat(start or dates[0])
    last = date.fromisoformat(end or dates[-1])
    one_day = timedelta(days=1)
    # Walk the tracked dates, not the calendar: the work is bounded by how much
    # was recorded, however wide a range the caller asks about.
    gaps: list[str] = []
    cursor: date | None = first
    for tracked in sorted({date.fromisoformat(d) for d in dates}):
        if cursor is None or tracked > last:
            break
        if tracked < cursor:
            continue
        if tracked > cursor:
            gaps.append(f"{cursor.isoformat()}..{(tracked - one_day).isoformat()}")
        cursor = tracked + one_day if tracked < date.max else None
    if cursor is not None and cursor <= last:
        gaps.append(f"{cursor.isoformat()}..{last.isoformat()}")
    return gaps


def _bounds(ledger: Ledger) -> str:
    dates = ledger.tracked_dates()
    return f"{dates[0]} to {dates[-1]}" if dates else "nowhere (nothing tracked yet)"


def _tracked_date(ledger: Ledger, args: dict[str, object], key: str) -> str:
    day = _date_arg(args, key, required=True)
    if day not in ledger.tracked_dates():
        raise ToolError(f"{day} has no tracked data; tracked dates run from {_bounds(ledger)}")
    return day  # type: ignore[return-value]


def _range(
    ledger: Ledger,
    args: dict[str, object],
    start_key: str = "start",
    end_key: str = "end",
    required: bool = True,
) -> tuple[str, str]:
    dates = ledger.tracked_dates()
    start = _date_arg(args, start_key, required) or (dates[0] if dates else "")
    end = _date_arg(args, end_key, required) or (dates[-1] if dates else "")
    if start > end:
        start, end = end, start
    return start, end


def _date_arg(args: dict[str, object], key: str, required: bool) -> str | None:
    value = str(args.get(key) or "").strip()
    if not value:
        if required:
            raise ToolError(f"{key} is required (YYYY-MM-DD)")
        return None
    try:
        return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        raise ToolError(f"{key} must be a date like 2026-08-07, got {value!r}") from None


def _number(value: object, default: float) -> float:
    try:
        number = float(value) if value not in (None, "") else default
    except (TypeError, ValueError, OverflowError):
        return default
    # "nan" and "inf" parse as floats but are not usable thresholds, and would
    # come back out as tokens that are not valid JSON.
    return number if math.isfinite(number) else default


def _seconds(segment: dict[str, object]) -> float:
    return float(segment.get("duration_seconds") or 0.0)


def _utc(value: object) -> datetime:
    parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _gap_seconds(earlier: object, later: object) -> float:
    return (_utc(later) - _utc(earlier)).total_seconds()


def _clock(value: object) -> str:
    return datetime.fromisoformat(str(value)).strftime("%H:%M")


def _h(seconds: float) -> float:
    return round(seconds / 3600, 1)


def _pct(part: float, whole: float) -> float:
    return round(part / whole * 100, 1) if whole else 0.0
