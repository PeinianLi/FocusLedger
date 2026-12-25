"""Task 2 uses synthetic, frozen points. No model server is required."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from focusledger.cli import main
from focusledger.config import build_default_config
from focusledger.services.event_linking import answer_graph, build_graph, graph_schema
from focusledger.services.node_extraction import ExtractionError
from focusledger.services.node_model import local_completion


def observation(i, source="chat"):
    when = f"2026-01-{i:02d}T12:00:00+00:00"
    return dict(id=f"e{i}", source=source, account="alias-do-not-forward", start=when, asof=when,
                refs=[f"local-id-{i}"], type="statement", what=f"message {i}")


def data():
    return dict(zone="UTC", nodes=[observation(3), observation(1), observation(4), observation(2, "photo")],
                audit=[{"extra": "do-not-forward"}], granularity="semantic")


def parent(i, **overrides):
    return dict(id=f"e{i}", rel="updates", strength="inferred", why="same reservation") | overrides


def reply(*parents):
    return json.dumps(dict(parents=parents))


def make():
    model = Mock(side_effect=[reply(), reply(parent(1), parent(2)), reply(parent(3))])
    return build_graph(data(), model)


class LinkTests(unittest.TestCase):
    def test_prefix_only_no_metadata_future_or_prior_model_output(self):
        calls = []

        def infer(system, payload):
            packet = json.loads(payload)
            calls.append(packet)
            self.assertNotIn("do-not-forward", payload)
            self.assertNotIn("local-id-", payload)
            self.assertNotIn("same reservation", payload)
            self.assertNotIn("message 4", payload if len(calls) < 3 else "")
            return reply(parent(1))

        result = build_graph(data(), infer)
        self.assertEqual([p["target"][0] for p in calls], ["e2", "e3", "e4"])
        self.assertEqual([[r[0] for r in p["earlier"]] for p in calls], [["e1"], ["e1", "e2"], ["e1", "e2", "e3"]])
        self.assertEqual(result["nodes"], data()["nodes"])
        self.assertEqual(result["calls"], 3)
        self.assertEqual(sum(t["candidates"] for t in result["trace"]), 6)

    def test_rejections_cannot_create_an_edge(self):
        response = reply(None, parent(2), parent(4), parent(99), parent(1, strength="maybe"),
                         parent(1, rel="causes"), parent(1, why=""), parent(1), parent(1))
        g = build_graph(data(), Mock(side_effect=[response, reply(), reply()]))
        self.assertEqual([(x["a"], x["b"]) for x in g["links"]], [("e1", "e2")])
        self.assertEqual(len(g["audit"]), 8)
        self.assertEqual(len(g["order"]), 4)
        self.assertEqual(g["trace"][0]["proposed"], 9)

    def test_forward_order_and_multiple_parents(self):
        g = make()
        self.assertEqual(len(g["links"]), 3)
        for e in g["links"]:
            self.assertLess(g["order"].index(e["a"]), g["order"].index(e["b"]))

    def test_empty_and_singleton_inputs_make_no_requests(self):
        fake = Mock()
        for rows in ([], [observation(1)]):
            self.assertFalse(build_graph(dict(zone="UTC", nodes=rows), fake)["links"])
        fake.assert_not_called()

    def test_rules_and_unsupported_inputs_fail_before_contact(self):
        fake = Mock()
        one = observation(1)
        for two in [one, observation(2) | {"refs": one["refs"]}, observation(2) | {"start": one["start"]},
                    observation(2) | {"asof": one["asof"]}, observation(2) | {"what": " "},
                    observation(2) | {"reference": "not permitted"}]:
            with self.assertRaises(ExtractionError):
                build_graph(dict(zone="UTC", nodes=[one, two]), fake)
        with self.assertRaises(ExtractionError):
            build_graph(data() | {"granularity": "rules"}, fake)
        fake.assert_not_called()

    def test_date_order_ties_and_scoped_refs(self):
        packet = data()
        packet["nodes"] = [observation(1) | {"id": "z", "source": "other"}, observation(1)]
        for row in packet["nodes"]:
            row.update(start="2026-01-01", asof="2026-01-01")
        g = build_graph(packet, Mock(return_value=reply(parent(1))))
        self.assertEqual(g["order"], ["e1", "z"])

    def test_abort_malformed_json_without_content_leak(self):
        fake = Mock(return_value="secret contents")
        with self.assertRaises(ExtractionError) as error:
            build_graph(data(), fake)
        self.assertEqual(fake.call_count, 2)
        self.assertNotIn("secret", str(error.exception))
        self.assertNotIn("secret", fake.call_args.args[0])

    def test_question_views_fresh_and_limited_to_paths(self):
        g = make()
        model = Mock(return_value='{"answer":"ok"}')
        result = answer_graph(g, model, question="which?", view="focus", focus="e1")
        self.assertEqual(result["visible"], ["e1", "e3", "e4"])
        self.assertEqual(result["links"], 2)
        self.assertNotIn("message 2", model.call_args.args[1])
        answer_graph(g, model, question="next?", view="nodes")
        self.assertNotIn("links", json.loads(model.call_args.args[1]))
        self.assertNotIn("which?", model.call_args.args[1])
        result = answer_graph(g, model, question="final?", view="graph")
        self.assertEqual(result["links"], 3)
        self.assertNotIn("same reservation", model.call_args.args[1])
        with self.assertRaises(ExtractionError):
            answer_graph(g, model, question="why", view="focus", focus="unknown")
        g["links"][0]["a"] = "e4"
        with self.assertRaises(ExtractionError):
            answer_graph(g, model, question="why")
        self.assertEqual(model.call_count, 3)

    def test_constrained_local_decoding_does_not_change_default_extractor(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = build_default_config(Path(tmp))
            body = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": reply()}}]})
            with patch("focusledger.services.llm._http_post", return_value=body) as call:
                for op in ("link", "ask", None):
                    schema = graph_schema(op) if op else None
                    local_completion(cfg, model="test", llama_url="http://127.0.0.1:9000",
                                     schema=schema)("system", "test")
                    fmt = call.call_args.args[1]["response_format"]
                    self.assertEqual(fmt["type"], "json_schema" if op else "json_object")
                    if op:
                        self.assertEqual(fmt["json_schema"]["schema"], schema)
        parents = graph_schema("link")["properties"]["parents"]
        self.assertEqual(parents["maxItems"], 6)
        self.assertEqual(parents["items"]["properties"]["why"]["maxLength"], 60)

    def test_over_budget_fails_before_any_inference(self):
        model = Mock()
        packet = dict(zone="UTC", nodes=[observation(i) | {"what": "a"*1100} for i in range(1, 14)])
        with self.assertRaises(ExtractionError):
            build_graph(packet, model)
        model.assert_not_called()

    def test_cli_frozen_source_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src, dest, answer = (root / f for f in ("input.json", "graph.json", "answer.json"))
            src.write_text(json.dumps(data()), encoding="utf8")
            fake = Mock(side_effect=[reply(), reply(), reply(), '{"answer":"ok"}'])
            args = ["events", "link", "--points", str(src), "--out", str(dest)]
            with patch("focusledger.commands.events_cmd.load_config", return_value=build_default_config(root)), \
                    patch("focusledger.commands.events_cmd.local_completion", return_value=fake):
                main(args)
                self.assertEqual(json.loads(dest.read_bytes())["source_sha256"], hashlib.sha256(src.read_bytes()).hexdigest())
                with self.assertRaises(SystemExit):
                    main(args)
                main(["events", "ask", "--dag", str(dest), "--question", "why?", "--out", str(answer)])
                self.assertEqual(json.loads(answer.read_bytes())["answer"], "ok")
                self.assertEqual(fake.call_count, 4)
