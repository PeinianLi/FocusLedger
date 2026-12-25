"""In-memory, single-user reconstruction. Callers choose inputs and supply inference."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Set
from dataclasses import dataclass, field
from datetime import date, datetime, timezone, tzinfo
from graphlib import CycleError, TopologicalSorter
from typing import Literal, get_args

EvidenceRelation = Literal["corroborates", "updates", "prepares", "enables", "responds", "settles"]
LINK_TYPES = get_args(EvidenceRelation)


@dataclass(frozen=True, order=True)
class Stream:
    source: str
    account: str = ""


@dataclass(frozen=True)
class Observation:
    """A record on one authorized stream. The record ID is scoped to that stream."""

    stream: Stream
    id: str
    when: datetime | date
    fields: tuple[tuple[str, str], ...] = field(default=(), repr=False)


@dataclass(frozen=True)
class Event:
    """A proposed event with a globally unique ID and local supporting record IDs."""

    id: str
    label: str
    records: tuple[str, ...]
    kind: str = "observation"
    label_mode: str = "provided"


@dataclass(frozen=True)
class Node:
    event: Event
    stream: Stream
    # Preserve precision. Never turn a transaction date into a midnight payment.
    observed: tuple[datetime | date, ...]


@dataclass(frozen=True)
class Edge:
    parent: str
    child: str
    kind: Literal["precedes", "motivates", "causes"] | EvidenceRelation
    reason: str


@dataclass(frozen=True)
class Graph:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    order: tuple[str, ...]  # Dependency order. Ties do not imply an observed sequence.


@dataclass(frozen=True)
class Claim:
    """A candidate user fact. Persistence, review and expiration belong to the caller."""

    text: str
    event_ids: tuple[str, ...]


Extractor = Callable[[tuple[Observation, ...]], Iterable[Event]]
Linker = Callable[[tuple[Node, ...]], Iterable[Edge]]
Projector = Callable[[Graph], Iterable[Claim]]


def _moment(when: date, zone: tzinfo) -> tuple[date, datetime | None]:
    if isinstance(when, datetime):
        if when.utcoffset() is None:
            raise ValueError("A timed observation requires an explicit UTC offset")
        return when.astimezone(zone).date(), when.astimezone(timezone.utc)
    if not isinstance(when, date):
        raise ValueError("Expected a date or an aware datetime")
    return when, None


def _key(when: date, zone: tzinfo) -> tuple:
    day, instant = _moment(when, zone)
    return day, instant is None, instant


def _before(a: date, b: date, zone: tzinfo) -> bool:
    day_a, time_a = _moment(a, zone)
    day_b, time_b = _moment(b, zone)
    if time_a is not None and time_b is not None:
        return time_a < time_b
    return day_a < day_b


def _check_refs(ids: tuple[str, ...], available: Set[str]) -> None:
    if not ids or len(set(ids)) != len(ids) or not set(ids) <= available:
        raise ValueError("Evidence must reference distinct, available IDs")


def extract_events(records: Iterable[Observation], *, allowed: Set[Stream],
                   extract: Extractor, zone: tzinfo) -> tuple[Node, ...]:
    """Mask before calling the extractor. Each invocation sees exactly one source/account."""
    groups: dict[Stream, dict[str, Observation]] = defaultdict(dict)
    for row in records:
        if row.stream not in allowed:
            continue
        if not row.id.strip() or not row.stream.source.strip() or row.id in groups[row.stream]:
            raise ValueError("Missing source or duplicate/empty observation ID")
        _moment(row.when, zone)
        groups[row.stream][row.id] = row
    nodes: dict[str, Node] = {}
    for stream, rows in sorted(groups.items()):
        ordered = tuple(sorted(rows.values(), key=lambda r: (_key(r.when, zone), r.id)))
        for event in extract(ordered):
            if not event.id.strip() or event.id in nodes or not event.label.strip():
                raise ValueError("Events require unique IDs and nonempty labels")
            _check_refs(event.records, rows.keys())
            observed = tuple(rows[key].when for key in event.records)
            nodes[event.id] = Node(event, stream, observed)
    return tuple(sorted(nodes.values(), key=lambda n: (min(_key(t, zone) for t in n.observed), n.event.id)))


def link_events(nodes: tuple[Node, ...], *, link: Linker, zone: tzinfo) -> Graph:
    """Validate a proposed DAG. The linker receives event labels and provenance, never raw fields."""
    by_id = {n.event.id: n for n in nodes}
    if len(nodes) != len(by_id):
        raise ValueError("Duplicate event ID")
    times = {}
    for node in nodes:
        if not node.event.id.strip() or not node.observed or len(node.observed) != len(node.event.records):
            raise ValueError("Invalid event evidence")
        for t in node.observed:
            _moment(t, zone)
        times[node.event.id] = node.observed

    edges = tuple(link(nodes))
    parents: dict[str, list[str]] = {key: [] for key in by_id}
    seen = set()
    for edge in edges:
        pair = (edge.parent, edge.child)
        if (edge.parent not in by_id or edge.child not in by_id or edge.parent == edge.child
                or pair in seen):
            raise ValueError("Unknown endpoint, self-link or duplicate edge")
        if edge.kind not in {"precedes", "motivates", "causes", *LINK_TYPES} or not edge.reason.strip():
            raise ValueError("An edge requires a supported relationship and a reason")
        left, right = times[edge.parent], times[edge.child]
        if all(_before(b, a, zone) for a in left for b in right):
            raise ValueError("Edge contradicts the observation order")
        if edge.kind == "precedes" and not all(_before(a, b, zone) for a in left for b in right):
            raise ValueError("Evidence does not establish strict precedence")
        parents[edge.child].append(edge.parent)
        seen.add(pair)
    try:
        order = tuple(TopologicalSorter(parents).static_order())
    except CycleError as exc:
        raise ValueError("Event links contain a cycle") from exc
    return Graph(nodes, edges, order)


def profile_candidates(graph: Graph, project: Projector) -> tuple[Claim, ...]:
    """Return reviewable hypotheses only. Do not save them to memory."""
    candidates = tuple(project(graph))
    available = {node.event.id for node in graph.nodes}
    for candidate in candidates:
        if not candidate.text.strip():
            raise ValueError("Empty profile claim")
        _check_refs(candidate.event_ids, available)
    return candidates
