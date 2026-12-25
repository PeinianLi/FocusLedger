"""Adapters for explicitly selected personal_timeline.show() records. No storage access."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Set
from datetime import date, datetime

from focusledger.services.events import Observation, Stream


def timeline_observations(timeline: Mapping, *, allowed: Set[Stream]) -> Iterator[Observation]:
    """Keep a narrow set of fields. Carry unavailable sources separately in the caller."""
    fields = {"bank": ("amount", "currency"), "mail": ("folder",), "screen": ("display", "primary")}
    for section in ("timed", "day_only"):
        for row in timeline[section]:
            stream = Stream(row["source"], row.get("account", ""))
            if stream not in allowed or stream.source not in fields:
                continue
            when = (datetime.fromisoformat(row["at"]) if section == "timed"
                    else date.fromisoformat(row["day"]))
            data = tuple((k, str(row[k])) for k in fields[stream.source] if k in row)
            yield Observation(stream, row["id"], when, data)
