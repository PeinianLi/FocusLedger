"""Parse only explicitly selected Task 1 record files, with no directory discovery."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone, tzinfo
from pathlib import Path

from focusledger.services.events import Observation, Stream
from focusledger.services.node_extraction import ExtractionError


def parse_time(value: str, year: int | None, zone: tzinfo) -> datetime | date:
    if re.fullmatch(r"\d\d-\d\d \d\d:\d\d(:\d\d)?", value):
        if year is None:
            raise ExtractionError("Month-day timestamps need --year.")
        value = f"{year:04d}-" + value
    if re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        return date.fromisoformat(value)
    if not re.match(r"^\d{4}-\d\d-\d\d[T ]\d\d:\d\d", value):
        raise ExtractionError("Expected ISO time or MM-DD HH:MM:SS.")
    when = datetime.fromisoformat(value)
    if when.utcoffset() is None:
        local = when.replace(tzinfo=zone)
        if (local.utcoffset() != local.replace(fold=1).utcoffset()
                or local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != when):
            raise ExtractionError("Ambiguous or missing local time. Provide a UTC offset.")
        return local
    return when


def read_sources(specs: list[str], *, zone: tzinfo, year: int | None,
                 mask: set[str]) -> tuple[list[Observation], dict[Stream, str]]:
    """Read CODE[@ACCOUNT]=FILE specs. A masked source is never opened."""
    records = []
    names = {}
    requested = set()
    for spec in specs:
        scope, sep, file = spec.partition("=")
        code, _, alias = scope.partition("@")
        if (not sep or not file or not re.fullmatch(r"[\w.-]{1,64}(@[\w.-]{1,64})?", scope)
                or scope in requested):
            raise ExtractionError("Use distinct --source CODE[@ACCOUNT]=FILE arguments.")
        requested.add(scope)
        if code in mask or scope in mask:
            continue
        stream = Stream(code, alias)
        try:
            obj = json.loads(Path(file).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, RecursionError):
            raise ExtractionError("Cannot read a selected UTF-8 JSON source.") from None
        if not isinstance(obj, dict) or set(obj) - {"source", "records"} or not isinstance(obj.get("records"), list):
            raise ExtractionError("Expected a raw source with only source and records.")
        name = obj.get("source", code)
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or re.search(r"[\ud800-\udfff]", name):
            raise ExtractionError("Invalid source name.")
        names[stream] = name
        for i, row in enumerate(obj["records"], 1):
            if (not isinstance(row, dict) or set(row) != {"id", "time", "text"}
                    or any(not isinstance(v, str) or not v.strip() or re.search(r"[\ud800-\udfff]", v)
                           for v in row.values())):
                raise ExtractionError(f"Record {i} needs nonempty id, time and text strings only.")
            try:
                when = parse_time(row["time"], year, zone)
            except ExtractionError:
                raise
            except (OverflowError, ValueError):
                raise ExtractionError(f"Invalid time on record {i}.") from None
            records.append(Observation(stream, row["id"], when, (("text", row["text"]),)))
    if mask - requested - {s.partition("@")[0] for s in requested}:
        raise ExtractionError("A mask does not match any specified source.")
    return records, names
