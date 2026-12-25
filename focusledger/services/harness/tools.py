"""Tool definitions, schemas and handlers. Changes are proposals only."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timezone
from sqlite3 import Error as SqliteError
from typing import Callable

from focusledger.services import search
from focusledger.services import workday as workday_service
from focusledger.services.activity import absences_between
from focusledger.services.alerts import list_distractions
from focusledger.services.changes import ABSENCE_LABELS, Proposal
from focusledger.services.classify import CATEGORIES, SCOPES, UNKNOWN
from focusledger.services.deliverables import attribute_time, list_deliverables, list_tasks
from focusledger.services.harness.facts import (
    UNKNOWN_APP,
    Ledger,
    ToolError,
    _absence_preview,
    _app_ranges,
    _brief,
    _clock,
    _clock_range,
    _day_span,
    _delta,
    _dominant,
    _first,
    _focus_blocks,
    _gap_seconds,
    _gaps,
    _h,
    _matches_scope,
    _number,
    _pct,
    _range,
    _range_stats,
    _seconds,
    _split_by_hour,
    _top,
    _tracked_date,
)
from focusledger.services.mcp_privacy import OTHER_APP, OTHER_SITE


# --------------------------------------------------------------------------
# tools
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, object]
    handler: Callable[[Ledger, dict[str, object]], dict[str, object]]

    def schema(self) -> dict[str, object]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


def _params(required: tuple[str, ...] = (), **properties: str) -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            name: {"type": "string", "description": text} for name, text in properties.items()
        },
        "required": list(required),
    }


def tool_list_days(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    dates = ledger.tracked_dates()
    if not dates:
        return {"tracked_days": 0, "note": "Nothing has been recorded yet."}
    raw_dates = {
        str(row[0])
        for row in ledger.conn.execute("SELECT DISTINCT local_date FROM raw_activity_events")
    }
    recent = dates[-7:]
    previous = dates[-14:-7]
    return {
        "first_date": dates[0],
        "last_date": dates[-1],
        "tracked_days": len(dates),
        "untracked_ranges": _gaps(dates),
        "attention_tracked_from": ledger.attention_tracked_from(),
        "last_7_tracked_days": {"start": recent[0], "end": recent[-1]},
        "previous_7_tracked_days": (
            {"start": previous[0], "end": previous[-1]} if previous else None
        ),
        "raw_dates": sorted(raw_dates.intersection(dates)),
    }


def tool_day_summary(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    day = _tracked_date(ledger, args, "date")
    facts = ledger.day(day)
    recorded = facts.recorded_seconds
    apps = facts.totals_by("process_name")
    categories = facts.totals_by("category")
    app_category = _dominant(facts.activity, "process_name", "category", facts.visible_name)
    states = facts.state_seconds()

    result: dict[str, object] = {
        "date": day,
        "attention_tracked": facts.attention_tracked,
        "recorded_hours": _h(recorded),
        "effective_hours": _h(facts.effective_seconds) if facts.attention_tracked else None,
        # Effective time follows the attention timeline, which also covers the
        # seconds between app samples, so on an all-active day it can edge past
        # recorded time; a share over 100% only confuses the model.
        "effective_share_of_recorded_pct": (
            min(100.0, _pct(facts.effective_seconds, recorded))
            if facts.attention_tracked else None
        ),
        "attention_state_hours": {k: _h(v) for k, v in states.most_common() if v >= 60},
        "locked_or_system_hours": _h(apps.get(UNKNOWN_APP, [0.0])[0]),
        "categories": [
            {
                "category": name,
                "hours": _h(fg),
                "effective_hours": _h(eff),
                "share_of_recorded_pct": _pct(fg, recorded),
            }
            for name, (fg, eff) in _top(categories, 9)
        ],
        "top_apps": [
            {
                "app": name,
                "category": app_category.get(name),
                "hours": _h(fg),
                "effective_hours": _h(eff),
            }
            for name, (fg, eff) in _top(apps, 8, skip=UNKNOWN_APP)
        ],
        "top_sites": [
            {"site": name, "hours": _h(fg), "effective_hours": _h(eff)}
            for name, (fg, eff) in _top(facts.totals_by("site"), 5)
        ],
        "focus_blocks": _focus_blocks(facts),
    }
    used = [s for s in facts.activity if s.get("process_name") != UNKNOWN_APP and _seconds(s) > 0]
    if used:
        result["first_activity"] = _clock(used[0]["started_at"])
        result["last_activity"] = _clock(used[-1]["ended_at"])

    view = workday_service.describe(ledger.conn, ledger.config, day)
    if view:
        result["workday"] = {
            "status": view.session["status"],
            "worked_hours": _h(view.worked_seconds),
            "paused_hours": _h(view.paused_seconds),
            "missing_data_hours": _h(view.missing_data_seconds),
        }
    alerts = list_distractions(ledger.conn, day)
    if alerts:
        result["distraction_alerts"] = len(alerts)
    span = _day_span(facts)
    if span:
        marked = absences_between(ledger.conn, span[0], span[1])
        if marked:
            result["marked_absent"] = [
                {"start": _clock(start.astimezone(span[2]).isoformat()),
                 "end": _clock(end.astimezone(span[2]).isoformat()), "label": label}
                for start, end, label in marked[:20]
            ]
    return result


def tool_range_summary(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    start, end = _range(ledger, args)
    stats = _range_stats(ledger, start, end)
    stats["per_day"] = [
        {
            "date": day,
            "recorded_hours": _h(facts.recorded_seconds),
            "effective_hours": _h(facts.effective_seconds) if facts.attention_tracked else None,
            "top_category": _first(_top(facts.totals_by("category"), 1)),
            "top_app": _first(_top(facts.totals_by("process_name"), 1, skip=UNKNOWN_APP)),
        }
        for day, facts in ((d, ledger.day(d)) for d in ledger.dates_between(start, end))
    ]
    return stats


def tool_compare_ranges(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    a_start, a_end = _range(ledger, args, "a_start", "a_end")
    b_start, b_end = _range(ledger, args, "b_start", "b_end")
    a = _range_stats(ledger, a_start, a_end)
    b = _range_stats(ledger, b_start, b_end)

    def per_day(stats: dict[str, object], category: str) -> float:
        for row in stats["categories"]:  # type: ignore[union-attr]
            if row["category"] == category:
                return float(row["hours_per_day"])
        return 0.0

    names = []
    for stats in (a, b):
        for row in stats["categories"]:  # type: ignore[union-attr]
            if row["category"] not in names:
                names.append(row["category"])
    return {
        "a": _brief(a),
        "b": _brief(b),
        "change_b_minus_a": {
            "effective_hours_per_day": _delta(
                a["effective_hours_per_day"], b["effective_hours_per_day"]
            ),
            "recorded_hours_per_day": _delta(
                a["recorded_hours_per_day"], b["recorded_hours_per_day"]
            ),
            "category_hours_per_day": {
                name: _delta(per_day(a, name), per_day(b, name)) for name in names
            },
        },
    }


def tool_app_usage(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    query = str(args.get("query") or "").strip().lower()
    if not query:
        raise ToolError("query is required, e.g. 'chrome' or 'github.com'")
    start, end = _range(ledger, args, required=False)
    matches: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    per_day = []
    recorded = 0.0
    for day in ledger.dates_between(start, end):
        facts = ledger.day(day)
        recorded += facts.recorded_seconds
        day_fg = day_eff = 0.0
        for key in ("process_name", "site"):
            for name, (fg, eff) in facts.totals_by(key).items():
                if ledger.privacy and name in (OTHER_APP, OTHER_SITE):
                    continue
                if query in name.lower():
                    matches[name][0] += fg
                    matches[name][1] += eff
                    day_fg += fg
                    day_eff += eff
        if day_fg >= 60:
            per_day.append(
                {"date": day, "hours": _h(day_fg), "effective_hours": _h(day_eff)}
            )
    if not matches:
        return {
            "query": query, "start": start, "end": end, "matches": [],
            "note": "No app or site name contains this text in the range. This tool "
                    "matches names only; for a category such as gaming use "
                    "range_summary or compare_ranges.",
        }
    total_fg = sum(fg for fg, _ in matches.values())
    total_eff = sum(eff for _, eff in matches.values())
    return {
        "query": query,
        "start": start,
        "end": end,
        "matches": [
            {"name": name, "hours": _h(fg), "effective_hours": _h(eff)}
            for name, (fg, eff) in _top(matches, 10)
        ],
        "total_hours": _h(total_fg),
        "total_effective_hours": _h(total_eff),
        "effective_share_pct": _pct(total_eff, total_fg),
        "share_of_recorded_pct": _pct(total_fg, recorded),
        "days_used": len(per_day),
        "per_day": per_day[-62:],
    }


def tool_timeline(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    day = _tracked_date(ledger, args, "date")
    min_minutes = _number(args.get("min_minutes"), default=10.0)
    window_from = str(args.get("from_time") or "00:00")
    window_to = str(args.get("to_time") or "24:00")

    blocks: list[dict[str, object]] = []
    for segment in ledger.day(day).activity:
        seconds = _seconds(segment)
        app = str(segment.get("process_name") or UNKNOWN_APP)
        last = blocks[-1] if blocks else None
        if last is None or last["app"] != app or _gap_seconds(last["_end"], segment["started_at"]) > 120:
            last = {
                "app": app,
                "category": segment.get("category"),
                "_start": segment["started_at"],
                "_seconds": 0.0,
                "_effective": 0.0,
                "_titles": Counter(),
            }
            blocks.append(last)
        last["_end"] = segment["ended_at"]
        last["_seconds"] += seconds
        last["_effective"] += seconds * float(segment.get("attention_weight") or 0.0)
        if not ledger.privacy or (ledger.privacy.level == "full" and not ledger.privacy.blocks_window(segment)):
            last["_titles"][str(segment.get("window_title") or "")] += seconds

    kept = [
        b for b in blocks
        if b["_seconds"] >= min_minutes * 60
        and window_from <= _clock(b["_start"]) < window_to
    ]
    truncated = len(kept) > 40
    if truncated:
        longest = sorted(kept, key=lambda b: b["_seconds"], reverse=True)[:40]
        kept = [b for b in kept if b in longest]
    return {
        "date": day,
        "min_minutes": min_minutes,
        "blocks": [
            {
                "start": _clock(b["_start"]),
                "end": _clock(b["_end"]),
                "minutes": round(b["_seconds"] / 60),
                "app": ledger.privacy.name("process_name", b["app"]) if ledger.privacy else b["app"],
                "category": b["category"],
                "effective_pct": _pct(b["_effective"], b["_seconds"]),
                **_timeline_title(b["_titles"], ledger.privacy),
            }
            for b in kept
        ],
        "truncated_to_longest_40": truncated,
    }


def _timeline_title(titles, privacy):
    if not titles:
        return {}
    text = titles.most_common(1)[0][0]
    title = privacy.title(text) if privacy else text[:80]
    return {"main_title": title} if title is not None else {}


def tool_hourly_profile(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    start, end = _range(ledger, args, required=False)
    effective: Counter = Counter()
    active: Counter = Counter()
    categories: dict[int, Counter] = defaultdict(Counter)
    days = 0
    for day in ledger.dates_between(start, end):
        facts = ledger.day(day)
        if not facts.attention_tracked:
            continue
        days += 1
        for segment in facts.attention:
            weight = float(segment.get("attention_weight") or 0.0)
            for hour, seconds in _split_by_hour(segment):
                effective[hour] += seconds * weight
        for segment in facts.activity:
            if segment.get("process_name") == UNKNOWN_APP:
                continue
            for hour, seconds in _split_by_hour(segment):
                active[hour] += seconds
                categories[hour][str(segment.get("category"))] += seconds
    if not days:
        return {"start": start, "end": end, "days_averaged": 0,
                "note": "No day in this range has keyboard/mouse attention data."}
    hours = [
        {
            "hour": f"{hour:02d}:00",
            "avg_effective_minutes": round(effective[hour] / days / 60, 1),
            "avg_app_minutes": round(active[hour] / days / 60, 1),
            "top_category": (categories[hour].most_common(1)[0][0] if categories[hour] else None),
        }
        for hour in range(24)
    ]
    ranked = sorted(hours, key=lambda row: row["avg_effective_minutes"], reverse=True)
    return {
        "start": start,
        "end": end,
        "days_averaged": days,
        "most_focused_hours": [row["hour"] for row in ranked[:3]],
        "least_focused_hours": [row["hour"] for row in ranked[-3:]],
        "hours": hours,
    }


def tool_deliverables(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    deliverables = list_deliverables(ledger.conn)
    if not deliverables:
        return {"deliverables": [],
                "note": "No deliverables are defined, so time cannot be linked to goals."}
    dates = ledger.tracked_dates()
    default_start = dates[-7] if len(dates) >= 7 else (dates[0] if dates else "")
    start, end = _range(ledger, {**args, "start": args.get("start") or default_start},
                        required=False)
    attributed: dict[str, float] = defaultdict(float)
    for day in ledger.dates_between(start, end):
        for entry in attribute_time(ledger.conn, ledger.day(day).activity):
            attributed[str(entry["id"])] += float(entry["effective_seconds"])
    open_tasks = list_tasks(ledger.conn, include_done=False)
    tasks_by_goal = defaultdict(list)
    for task in open_tasks:
        tasks_by_goal[task["deliverable_id"]].append(task["title"])
    aliases = {}
    if ledger.privacy and ledger.privacy.level == "standard":
        aliases = ledger.privacy.aliases(str(d["id"]) for d in deliverables)
    return {
        "start": start,
        "end": end,
        "deliverables": [
            {
                "title": (aliases[str(d["id"])] if aliases else
                          ledger.privacy.user_text(d["title"]) if ledger.privacy else d["title"]),
                "status": d["status"],
                "priority": d["priority"],
                "due_date": d["due_date"],
                "effective_hours_in_range": _h(attributed.get(str(d["id"]), 0.0)),
                **({"open_task_count": len(tasks_by_goal[d["id"]])} if aliases else
                   {"open_tasks": [ledger.privacy.user_text(t) if ledger.privacy else t
                                   for t in tasks_by_goal[d["id"]][:8]]}),
            }
            for d in deliverables
        ],
    }


_AWAITING = (
    "Nothing has changed yet. Tell the user exactly what this would change, using "
    "the preview figures, and that it needs their approval."
)


def tool_mark_absent(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    day = _tracked_date(ledger, args, "date")
    label = str(args.get("label") or "").strip().lower()
    if label not in ABSENCE_LABELS:
        raise ToolError(f"label must be one of: {', '.join(ABSENCE_LABELS)}")
    facts = ledger.day(day)
    app = str(args.get("app") or "").strip()
    if app:
        ranges = _app_ranges(facts, app)
        if not ranges:
            names = [name for name, _ in _top(facts.totals_by("process_name"), 10)]
            raise ToolError(f"'{app}' was never in front on {day}; apps that day: {', '.join(names)}")
        what = f"every stretch when {app} was in front"
    else:
        ranges = [_clock_range(facts, day, args)]
        what = f"{_clock(ranges[0][0].isoformat())}-{_clock(ranges[0][1].isoformat())}"
    preview = _absence_preview(facts, ranges)
    proposal = Proposal(
        action="mark_absent",
        arguments={
            "date": day,
            "label": label,
            "app": app or None,
            "note": str(args.get("note") or "") or None,
            "ranges": [[s.astimezone(timezone.utc).isoformat(), e.astimezone(timezone.utc).isoformat()]
                       for s, e in ranges],
        },
        summary=f"Mark {what} on {day} as {label} ({preview['marked_hours']} h)",
        preview=preview,
    )
    ledger.proposals.append(proposal)
    return {"status": "awaiting_user_approval", "proposal_id": proposal.id,
            "summary": proposal.summary, "preview": preview, "note": _AWAITING}


def tool_correct_category(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    scope = str(args.get("scope") or "").strip()
    pattern = str(args.get("pattern") or "").strip().lower()
    category = str(args.get("category") or "").strip()
    if scope not in SCOPES:
        raise ToolError(f"scope must be one of: {', '.join(SCOPES)}")
    if not pattern:
        raise ToolError("pattern is required, e.g. 'explorer.exe' or 'youtube.com'")
    if category not in CATEGORIES:
        raise ToolError(f"category must be one of: {', '.join(CATEGORIES)}")
    recent = ledger.tracked_dates()[-7:]
    if scope == "process":
        # Resolve human/spoken names to a *single observed* app before showing
        # the approval card. Never broaden the approved rule at apply time.
        observed = {str(s["process_name"]).strip().lower()
                    for day in recent for s in ledger.day(day).activity
                    if s.get("process_name") and s["process_name"] != UNKNOWN_APP and _seconds(s) > 0}
        if pattern not in observed:
            def stem(name):
                return "".join(name.removesuffix(".exe").split())

            matches = [name for name in observed if stem(name) == stem(pattern)]
            if len(matches) != 1:
                raise ToolError("Process not found or ambiguous in the last 7 tracked days. "
                                "Check the exact foreground app name with day_summary. No rule proposed.")
            pattern = matches[0]
    current = ledger._rules.get("corrections", {}).get(scope, {}).get(pattern)  # type: ignore[union-attr]
    hours: Counter = Counter()
    for day in recent:
        for segment in ledger.day(day).activity:
            if _matches_scope(segment, scope, pattern):
                hours[str(segment.get("category"))] += _seconds(segment)
    preview = {
        "scope": scope,
        "pattern": pattern,
        "new_category": category,
        "replaces_correction": current,
        "last_7_tracked_days": {
            "start": recent[0] if recent else None,
            "end": recent[-1] if recent else None,
            "matching_hours": _h(sum(hours.values())),
            "current_categories": {name: _h(sec) for name, sec in hours.most_common()},
        },
    }
    proposal = Proposal(
        action="correct_category",
        arguments={"scope": scope, "pattern": pattern, "category": category},
        summary=f"Always classify {scope} '{pattern}' as {category}"
                + (f" (replacing {current})" if current else ""),
        preview=preview,
    )
    ledger.proposals.append(proposal)
    return {"status": "awaiting_user_approval", "proposal_id": proposal.id,
            "summary": proposal.summary, "preview": preview, "note": _AWAITING}


def tool_search(ledger: Ledger, args: dict[str, object]) -> dict[str, object]:
    if args.keys() - {"query", "kinds", "start", "end"}:
        raise ToolError("Use query and optional kinds, start, and end.")
    kinds = args.get("kinds")
    if kinds is not None and not isinstance(kinds, list):
        raise ToolError("kinds must be an array of memory, turn, or title.")
    try:
        return search.search(ledger.conn, ledger.config, args.get("query"), kinds=kinds,
                             start=args.get("start"), end=args.get("end"))
    except (ValueError, OSError, SqliteError) as exc:
        raise ToolError(str(exc)) from exc


_DATE = "Local date, YYYY-MM-DD."
TOOLS: tuple[Tool, ...] = (
    Tool(
        "list_days",
        "Index of the tracked data: first and last tracked date, untracked gaps, "
        "when keyboard/mouse attention tracking began, and ready-made ranges for "
        "the last 7 and previous 7 tracked days. Call this first.",
        _params(),
        tool_list_days,
    ),
    Tool(
        "day_summary",
        "One day in detail: recorded and effective hours, attention states, time "
        "per category, top apps and sites, focus blocks of 25+ minutes, first and "
        "last activity, workday and distraction alerts.",
        _params(("date",), date=_DATE),
        tool_day_summary,
    ),
    Tool(
        "range_summary",
        "Totals and per-day averages over a date range: recorded and effective "
        "hours, time per category, top apps, best and worst day, and one line per day.",
        _params(("start", "end"), start=_DATE, end=_DATE),
        tool_range_summary,
    ),
    Tool(
        "compare_ranges",
        "Compare two date ranges (a = earlier, b = later). Returns both summaries "
        "and the already computed per-day changes, including per category.",
        _params(
            ("a_start", "a_end", "b_start", "b_end"),
            a_start=_DATE, a_end=_DATE, b_start=_DATE, b_end=_DATE,
        ),
        tool_compare_ranges,
    ),
    Tool(
        "app_usage",
        "Time spent in apps or websites whose name contains `query` (e.g. "
        "'chrome', 'terraria', 'github.com'), per day and in total. Matches names, "
        "not categories. Range defaults to all tracked days.",
        _params(("query",), query="Part of an app or site name.", start=_DATE, end=_DATE),
        tool_app_usage,
    ),
    Tool(
        "timeline",
        "What happened during one day, in order: blocks of continuous use of one "
        "app with start/end time, category, share of effective attention and the "
        "main window title. Use from_time/to_time (HH:MM) to zoom in. These blocks are "
        "not focus blocks: a focus block is sustained attention across apps, and "
        "day_summary returns those.",
        _params(
            ("date",),
            date=_DATE,
            from_time="Optional start of the window, HH:MM.",
            to_time="Optional end of the window, HH:MM.",
            min_minutes="Minimum block length in minutes (default 10). For a narrow window use 0 or 1.",
        ),
        tool_timeline,
    ),
    Tool(
        "hourly_profile",
        "Daily rhythm: average effective and app minutes for each hour of the "
        "day, plus the most and least focused hours. Range defaults to all "
        "tracked days.",
        _params(start=_DATE, end=_DATE),
        tool_hourly_profile,
    ),
    Tool(
        "deliverables",
        "The user's deliverables (goals) with status, due date, open tasks and "
        "effective hours linked to each in a range (default: last 7 tracked days).",
        _params(start=_DATE, end=_DATE),
        tool_deliverables,
    ),
    Tool(
        "search",
        "Find relevant window titles, past conversations or saved agreements by their content. "
        "Send a topic or short phrase. title_total_hours counts only titles containing every term listed in counted_terms. "
        "counted_titles lists the titles counted. related_total_hours estimates time on semantic neighbors. For overall totals, "
        "shares or comparisons use the activity summary tools. kinds is an optional array.",
        {"type": "object", "properties": {
            "query": {"type": "string", "description": "A topic or short phrase. Avoid a whole question."},
            "kinds": {"type": "array", "items": {"type": "string", "enum": ["memory", "turn", "title"]}},
            "start": {"type": "string", "description": _DATE},
            "end": {"type": "string", "description": _DATE},
        }, "required": ["query"], "additionalProperties": False},
        tool_search,
    ),
    Tool(
        "mark_absent",
        "PROPOSE marking time on one day as time the user was away from the computer "
        f"(label: {', '.join(ABSENCE_LABELS)}). Marked time counts as idle with no "
        "effective attention. Give either app (e.g. '(unknown)' for the lock screen) to "
        "mark every stretch that app was in front, or start_time and end_time (HH:MM; an "
        "end before the start runs past midnight). When the user names an app, pass app "
        "rather than clock times read off the timeline, so no stretch is missed. "
        "Nothing is written until the user approves.",
        _params(
            ("date", "label"),
            date=_DATE,
            label=f"One of {', '.join(ABSENCE_LABELS)}; use the word the user said "
            "(离线 offline, 睡觉 sleep, 外出 away, 吃饭 meal, 休息 break).",
            app="Optional: mark every stretch this app was in front.",
            start_time="Optional start, HH:MM (use with end_time).",
            end_time="Optional end, HH:MM.",
            note="Optional short note from the user.",
        ),
        tool_mark_absent,
    ),
    Tool(
        "correct_category",
        "PROPOSE always classifying an app (scope 'process', e.g. 'explorer.exe'), a "
        "site (scope 'site', e.g. 'youtube.com') or a title keyword (scope "
        f"'title_keyword') as a category ({', '.join(c for c in CATEGORIES if c != UNKNOWN)}). "
        "Re-explains all history. Nothing is written until the user approves.",
        _params(("scope", "pattern", "category"),
                scope="process, site or title_keyword.",
                pattern="The app name, site or keyword.",
                category="The category to use."),
        tool_correct_category,
    ),
)
WRITE_TOOLS = frozenset({"mark_absent", "correct_category"})
TOOLS_BY_NAME = {tool.name: tool for tool in TOOLS}


def run_tool(ledger: Ledger, name: str, arguments: dict[str, object]) -> dict[str, object]:
    tool = TOOLS_BY_NAME.get(name)
    if tool is None:
        return {"error": f"unknown tool '{name}'; available: {', '.join(TOOLS_BY_NAME)}"}
    try:
        return tool.handler(ledger, arguments)
    except ToolError as exc:
        return {"error": str(exc)}
