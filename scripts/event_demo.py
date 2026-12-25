"""A deterministic wiring example for the two event stages. No account or model access."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone

from focusledger.services.events import (
    Claim,
    Edge,
    Event,
    Observation,
    Stream,
    extract_events,
    link_events,
    profile_candidates,
)

SOURCES = ("chat", "assistant", "mail", "photo")


def sample():
    start = datetime(2026, 12, 29, 8, tzinfo=timezone.utc)
    # Intentionally interleaved. No labels, DAG edges or expected answers in raw fields.
    return [
        Observation(Stream("mail"), "m1", start + timedelta(days=1), (("subject", "Pasta order delivered"),)),
        Observation(Stream("chat"), "c1", start, (("text", "Come cook with us on New Year's Eve?"),)),
        Observation(Stream("photo"), "p1", start + timedelta(days=2), (("caption", "Pasta at the gathering"),)),
        Observation(Stream("assistant"), "a1", start + timedelta(hours=1), (("text", "Pasta recipe for the gathering"),)),
    ]


def example_extractor(rows):
    # Replace this small fixture rule with a local extractor in a separate context per stream.
    rules = (("come cook", "invitation"), ("recipe", "recipe"), ("delivered", "delivery"),
             ("pasta at", "meal"))
    for row in rows:
        text = " ".join(value for _, value in row.fields).casefold()
        for phrase, label in rules:
            if phrase in text:
                yield Event(label, label, (row.id,))
                break


def example_linker(nodes):
    # These are fixture hypotheses to exercise the contract. They are not model predictions.
    ids = {n.event.id for n in nodes}
    for edge in (
        Edge("invitation", "recipe", "motivates", "Recipe mentions the gathering"),
        Edge("recipe", "meal", "enables", "Same meal and gathering"),
        Edge("delivery", "meal", "enables", "The purchased ingredient matches the dish"),
    ):
        if {edge.parent, edge.child} <= ids:
            yield edge


def demo(hidden=()):
    allowed = {Stream(name) for name in SOURCES if name not in hidden}
    nodes = extract_events(sample(), allowed=allowed, extract=example_extractor, zone=timezone.utc)
    graph = link_events(nodes, link=example_linker, zone=timezone.utc)

    def project(g):
        if {"recipe", "meal"} <= set(g.order):
            yield Claim("May have tried a pasta recipe for the gathering", ("recipe", "meal"))

    return graph, profile_candidates(graph, project)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mask", nargs="+", choices=SOURCES, default=[])
    graph, claims = demo(parser.parse_args().mask)
    print("Synthetic records and fixture rules only")
    for node in graph.nodes:
        print(node.observed[0].isoformat(), node.stream.source, node.event.id, node.event.records)
    for edge in graph.edges:
        print(edge.parent, "->", edge.child, edge.kind, edge.reason)
    for claim in claims:
        print("For review only", claim.text, claim.event_ids)
