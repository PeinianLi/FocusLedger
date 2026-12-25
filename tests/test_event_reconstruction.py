from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock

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
from focusledger.services.timeline_events import timeline_observations

UTC = timezone.utc
MEAL = Stream("chat", "friends")
MAIL = Stream("mail", "personal")
BANK = Stream("bank", "checking")
PHOTO = Stream("photo")
AI = Stream("ai")
START = datetime(2026, 12, 29, 9, tzinfo=UTC)


def pick(rows):
    return [Event(row.stream.source + "-" + row.id, "Synthetic " + row.id, (row.id,)) for row in rows]


class ReconstructionTests(TestCase):
    def setUp(self):
        self.records = [
            Observation(PHOTO, "meal", START + timedelta(days=2)),
            Observation(MAIL, "receipt", START + timedelta(days=1)),
            Observation(AI, "recipe", START + timedelta(hours=1)),
            Observation(MEAL, "invite", START, (("body", "private marker"),)),
        ]
        self.streams = {MEAL, MAIL, PHOTO, AI}
        self.nodes = extract_events(self.records, allowed=self.streams, extract=pick, zone=UTC)

    def graph(self, *edges):
        return link_events(self.nodes, zone=UTC, link=lambda _: edges)

    def test_four_streams_fan_in_and_profile_provenance(self):
        self.assertEqual([n.event.id for n in self.nodes],
                         ["chat-invite", "ai-recipe", "mail-receipt", "photo-meal"])
        graph = self.graph(
            Edge("chat-invite", "ai-recipe", "motivates", "Menu planned in response to invitation"),
            Edge("ai-recipe", "photo-meal", "enables", "Recipe for the pictured dish"),
            Edge("mail-receipt", "photo-meal", "enables", "Ingredients delivered"),
        )
        self.assertEqual(graph.order[-1], "photo-meal")
        self.assertEqual(len(graph.edges), 3)
        guess = Claim("Tested a recipe for the gathering", ("ai-recipe", "photo-meal"))
        self.assertEqual(profile_candidates(graph, lambda _: [guess]), (guess,))
        with self.assertRaises(ValueError):
            profile_candidates(graph, lambda _: [Claim("Unknown", ("missing",))])
        self.assertNotIn("private marker", repr(graph))
        self.assertFalse(any(hasattr(n, "fields") for n in graph.nodes))

    def test_masking_precedes_extraction_and_linking(self):
        other = Stream("mail", "other")
        extract = Mock(side_effect=pick)
        rows = [*self.records, Observation(other, "receipt", START)]
        nodes = extract_events(rows, allowed={MAIL}, extract=extract, zone=UTC)
        extract.assert_called_once_with((self.records[1],))
        self.assertEqual(nodes[0].stream, MAIL)
        self.assertEqual(extract_events(rows, allowed=set(), extract=pick, zone=UTC), ())
        with self.assertRaises(ValueError):
            link_events(nodes, link=lambda _: [Edge("chat-invite", "mail-receipt", "causes", "test")], zone=UTC)

    def test_extractor_cannot_reference_another_stream_or_repeat_ids(self):
        for refs in [("receipt",), (), ("invite", "invite")]:
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                extract_events(self.records, allowed={MEAL, MAIL}, zone=UTC,
                               extract=lambda rows: [Event("x", "test", refs)])
        with self.assertRaises(ValueError):
            extract_events(self.records * 2, allowed=self.streams, extract=pick, zone=UTC)

    def test_no_temporal_edge_is_inferred_or_reversed(self):
        self.assertEqual(self.graph().edges, ())
        edge = Edge("chat-invite", "photo-meal", "precedes", "Known timestamp order")
        self.assertEqual(self.graph(edge).edges, (edge,))
        for invalid in [
            (edge, edge),
            (Edge("chat-invite", "chat-invite", "enables", "self"),),
            (Edge("photo-meal", "chat-invite", "causes", "reversed"),),
            (Edge("ai-recipe", "photo-meal", "causes", ""),),
        ]:
            with self.subTest(edges=invalid), self.assertRaises(ValueError):
                self.graph(*invalid)

    def test_cycle_with_unordered_days_is_rejected(self):
        rows = [Observation(MEAL, key, START.date()) for key in ("a", "b", "c")]
        self.nodes = extract_events(rows, allowed={MEAL}, extract=pick, zone=UTC)
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.graph(*(Edge("chat-" + a, "chat-" + b, "enables", "test")
                         for a, b in [("a", "b"), ("b", "c"), ("c", "a")]))

    def test_fixture_demo_recomputes_edges_and_claims_under_masking(self):
        from scripts.event_demo import demo

        graph, claims = demo()
        self.assertEqual((len(graph.nodes), len(graph.edges), len(claims)), (4, 3, 1))
        masked, claims = demo(["assistant"])
        self.assertEqual([(e.parent, e.child) for e in masked.edges], [("delivery", "meal")])
        self.assertEqual(claims, ())
        self.assertNotIn("recipe", masked.order)

    def test_timezones_and_account_scoped_order(self):
        rows = [Observation(MAIL, "later", START), Observation(MAIL, "earlier",
                START.replace(tzinfo=timezone(timedelta(hours=2))))]
        extract = Mock(side_effect=pick)
        extract_events(rows, allowed={MAIL}, extract=extract, zone=UTC)
        extract.assert_called_once_with(tuple(reversed(rows)))
        with self.assertRaises(ValueError):
            extract_events([Observation(MAIL, "x", datetime(2026, 1, 1))],
                           allowed={MAIL}, extract=pick, zone=UTC)

    def test_timeline_adapter_respects_day_precision_and_field_scope(self):
        timeline = {"timed": [
            {"source": "mail", "account": "personal", "at": START.isoformat(),
             "folder": "inbox", "id": "a", "body": "not for the linker"},
            {"source": "screen", "id": "b", "at": START.isoformat(), "display": "display 1"},
        ], "day_only": [{"source": "bank", "account": "checking", "day": "2026-12-29",
                         "id": "c", "amount": "-50", "currency": "USD", "description": "private"}]}
        allowed = {MAIL, BANK}
        rows = list(timeline_observations(timeline, allowed=allowed))
        self.assertEqual(rows[0].fields, (("folder", "inbox"),))
        self.assertEqual(rows[1].when, date(2026, 12, 29))
        self.assertNotIn("description", dict(rows[1].fields))
        self.nodes = extract_events(rows, allowed=allowed, zone=UTC, extract=pick)
        with self.assertRaisesRegex(ValueError, "precedence"):
            self.graph(Edge("mail-a", "bank-c", "precedes", "same day"))
