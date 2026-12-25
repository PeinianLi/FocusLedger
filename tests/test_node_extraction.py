from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from focusledger.cli import main
from focusledger.config import build_default_config
from focusledger.services import llm
from focusledger.services.events import Observation, Stream
from focusledger.services.node_extraction import ExtractionError, extract_nodes
from focusledger.services.node_model import local_completion
from focusledger.services.node_sources import parse_time, read_sources


UTC = timezone.utc
CHAT = Stream("chat", "personal")
MAIL = Stream("mail", "school")
NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


def row(stream, key, minute, text="test"):
    return Observation(stream, key, NOW + timedelta(minutes=minute), (("text", text),))


def reply(*ends):
    return json.dumps({"events": [{"end": n, "what": "A message", "type": "statement"} for n in ends]})


class NodeTests(unittest.TestCase):
    def test_separate_contexts_source_order_and_exact_coverage(self):
        calls = []

        def complete(system, prompt):
            data = json.loads(prompt)
            calls.append(data["records"])
            self.assertNotIn("unselected", prompt + system)
            return reply(2, 3) if data["count"] == 3 else reply(1)

        rows = [row(CHAT, "c", 4, "third"), row(CHAT, "a", 0, "first"),
                row(MAIL, "a", 1, "mail-only"), row(CHAT, "b", 2, "second"),
                row(Stream("mail", "personal"), "z", 1, "unselected")]
        result = extract_nodes(rows, zone=UTC, allowed={CHAT, MAIL}, complete=complete)
        self.assertEqual([[r[2]["text"] for r in batch] for batch in calls],
                         [["first", "second", "third"], ["mail-only"]])
        self.assertEqual(result.calls, 2)
        self.assertEqual([n.event.records for n in result.nodes], [("a",), ("a", "b"), ("c",)])
        self.assertEqual(result.nodes[1].observed, (NOW, NOW + timedelta(minutes=2)))
        self.assertEqual(result.points()["nodes"][0]["account"], "school")
        self.assertEqual(result.points()["nodes"][1]["id"], "E002")
        self.assertNotIn("mail-only", json.dumps(result.points()))

    def test_peer_and_gap_hints_with_verbatim_short_quotes(self):
        rows = [row(CHAT, "a", 0, "Ada　餐费我付了180"),
                row(CHAT, "b", 1, "Ada　你给我90就行"),
                row(CHAT, "c", 2, "Bo → Ada　OK"),
                row(CHAT, "d", 3, "Bo → Cal　明天见"),
                row(CHAT, "e", 18, "Cal　好")]
        model = Mock(return_value=reply(3, 4, 5))
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model, person="Bo")
        self.assertEqual(json.loads(model.call_args.args[1])["suggested_ends"], [3, 4, 5])
        self.assertEqual(result.nodes[0].event.label, "Ada「餐费我付了180 / 你给我90就行」；Bo → Ada「OK」")
        self.assertEqual(result.points()["quoted_nodes"], ["E001", "E002"])

    def test_long_or_mixed_records_keep_summary(self):
        rows = [row(CHAT, "a", 0, "Ada　" + "x" * 240), row(CHAT, "b", 1, "Ada　ok"),
                row(CHAT, "c", 2, "unnamed note")]
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=Mock(return_value=reply(1, 3)))
        self.assertFalse(result.points()["quoted_nodes"])
        self.assertEqual([n.event.label for n in result.nodes], ["A message"] * 2)

    def test_reextract_only_merged_sessions_with_local_indices(self):
        rows = [row(CHAT, "a", 0, "shop"), row(CHAT, "b", 1, "list"),
                row(CHAT, "c", 2, "pay"), row(CHAT, "d", 20, "drive")]
        model = Mock(side_effect=[reply(1, 4), reply(2), reply(1)])
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model)
        self.assertEqual([n.event.records for n in result.nodes], [("a",), ("b", "c"), ("d",)])
        self.assertEqual(result.audit[0]["split_before"], ["d"])
        packets = [json.loads(c.args[1]) for c in model.call_args_list]
        self.assertEqual([r[0] for r in packets[1]["records"]], [1, 2])
        self.assertNotIn("drive", str(packets[1]))
        self.assertNotIn("pay", str(packets[2]))

    def test_retries_once_with_identical_records_never_injects_previous_output(self):
        model = Mock(side_effect=["bad-output", reply(1)])
        result = extract_nodes([row(CHAT, "a", 0)], allowed={CHAT}, zone=UTC, complete=model)
        self.assertEqual(result.audit[0]["issue"], "retry")
        first, last = [c.args for c in model.call_args_list]
        self.assertEqual(first[1], last[1])
        self.assertNotIn("bad-output", last[0])

    def test_invalid_partitions_fail_closed(self):
        for bad in [reply(1), reply(0, 2), reply(2, 2), reply(2, 1), reply(True, 2), reply(3),
                    reply(1.5, 2), "{}", '{"events":[{"refs":["fake"],"end":2,"type":"action","what":"x"}]}',
                    '{"events":[{"end":2,"type":"action","what":""}]}']:
            with self.subTest(bad=bad):
                model = Mock(return_value=bad)
                with self.assertRaises(ExtractionError):
                    extract_nodes([row(CHAT, "a", 0), row(CHAT, "b", 1)], allowed={CHAT},
                                  zone=UTC, complete=model)
                self.assertEqual(model.call_count, 2)

    def test_ties_chunks_and_unselected_streams(self):
        rows = [row(CHAT, key, 0) for key in ("b", "a", "d", "c", "e")]
        model = Mock(side_effect=[reply(2), reply(2), reply(1)])
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, batch_size=2, complete=model)
        self.assertEqual([n.event.records for n in result.nodes], [("a", "b"), ("c", "d"), ("e",)])
        self.assertEqual([entry["first"] for entry in result.audit], ["c", "e"])
        self.assertFalse(extract_nodes(rows, allowed=set(), zone=UTC, complete=model).nodes)
        self.assertEqual(model.call_count, 3)

    def test_duplicate_ids_and_overlong_input_are_not_sent(self):
        model = Mock()
        for rows in [[row(CHAT, "x", 1)] * 2, [row(CHAT, "x", 1, "text" * 4000)]]:
            with self.assertRaises(ValueError):
                extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model)
        model.assert_not_called()

    def test_independent_items_cannot_describe_a_previous_item(self):
        stream = Stream("photos")
        rows = [row(stream, "p1", 0, "bridge"), row(stream, "p2", 30, "receipt")]
        model = Mock(return_value=reply(1))
        result = extract_nodes(rows, allowed={stream}, zone=UTC, complete=model)
        self.assertEqual(result.calls, 2)
        self.assertEqual([n.event.records for n in result.nodes], [("p1",), ("p2",)])
        self.assertNotIn("bridge", model.call_args_list[1].args[1])
        self.assertNotIn("receipt", model.call_args_list[0].args[1])

    def test_rule_baseline_is_model_free_and_not_cut_by_token_limits(self):
        model = Mock(side_effect=AssertionError("no inference expected"))
        rows = [row(CHAT, "a", 0, "Ada　" + "x" * 20000), row(CHAT, "b", 1, "Bo → Ada　ack"),
                row(CHAT, "c", 2, "Bo → Cal　hello"), row(CHAT, "d", 18, "Cal　hi")]
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model, person="Bo",
                               batch_size=1, granularity="rules")
        self.assertEqual(result.calls, 0)
        model.assert_not_called()
        self.assertNotIn("ack", str(result.points()["nodes"]))
        self.assertEqual([n.event.records for n in result.nodes], [("a", "b"), ("c",), ("d",)])

    def test_semantic_model_selects_boundaries_and_preserves_speakers(self):
        rows = [row(CHAT, "m1", 0, "Ada　That date conflicts with our booking."),
                row(CHAT, "m2", 1, "Bo → Ada　How about Monday instead?"), row(CHAT, "m3", 2, "Ada　Yes")]
        labels = ("dispute", "proposal", "acceptance")
        model = Mock(side_effect=['{"objection":1,"remedy":2,"accepted":3,"rejected":0}'])
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model, person="Bo", granularity="semantic")
        self.assertNotIn("suggested_ends", model.call_args.args[1])
        self.assertEqual(result.audit[0]["split_before"], ["m2", "m3"])
        self.assertEqual([n.event.kind for n in result.nodes], list(labels))
        self.assertEqual(result.nodes[-1].event.label, "Ada「Yes」")
        self.assertEqual(result.points()["quoted_nodes"], ["E001", "E002", "E003"])
        self.assertEqual(result.audit[0]["evidence"]["accepted"], "m3")
        negative = Mock(side_effect=['{"objection":0,"remedy":0,"accepted":0,"rejected":0}',
                                     '{"question":0,"proof":0,"charge":0}', reply(3)])
        keep = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=negative,
                             person="Bo", granularity="semantic")
        self.assertEqual(keep.nodes[0].event.records, ("m1", "m2", "m3"))
        self.assertFalse(keep.audit)

    def test_semantic_prompt_only_sees_the_current_session_and_scoped_account(self):
        rows = [row(CHAT, "x1", 1, "first turn"), row(CHAT, "x2", 2, "second turn"),
                row(CHAT, "x3", 17, "later session"), row(MAIL, "x3", 1, "hidden")]
        model = Mock(side_effect=[reply(2), reply(1)])
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model, granularity="semantic")
        self.assertEqual(result.calls, 2)
        packets = [c.args[1] for c in model.call_args_list]
        self.assertNotIn("later session", packets[0])
        self.assertNotIn("first turn", packets[1])
        self.assertNotIn("hidden", str(packets))
        self.assertNotIn("x1", str(packets))
        self.assertEqual(json.loads(packets[1])["records"][0][0], 1)

    def test_reject_invalid_and_non_alternating_transition_claims(self):
        rows = [row(CHAT, "f", 0, "Kay　I paid 10"), row(CHAT, "g", 1, "Kay　your share is 5"),
                row(CHAT, "h", 2, "Bo → Kay　sure")]
        for bad in ['{"objection":1,"remedy":2,"accepted":3,"rejected":0}',
                    '{"objection":1,"remedy":2,"accepted":3,"rejected":3}',
                    '{"objection":true,"remedy":2,"accepted":3,"rejected":0}',
                    '{"objection":1,"remedy":3,"accepted":4,"rejected":0}',
                    '{"objection":1,"remedy":2,"accepted":3,"rejected":0,"extra":1}', 'secret error']:
            with self.subTest(bad=bad):
                model = Mock(side_effect=[bad, '{"question":1,"proof":1,"charge":2}', reply(3)])
                result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model,
                                       granularity="semantic", person="Bo")
                self.assertEqual(len(result.nodes), 1)
                self.assertNotIn("secret error", str(result.audit))
                self.assertEqual(result.calls, 3)

    def test_model_selects_allocation_cut_and_not_a_hardcoded_index(self):
        rows = [row(CHAT, str(i), i, t) for i, t in enumerate(
            ["Bo → Kay　what was parking?", "Kay　15", "Bo → Kay　thanks",
             "Bo → Kay　cover half please", "Kay　sure"], 1)]
        model = Mock(side_effect=['{"objection":0,"remedy":0,"accepted":0,"rejected":0}',
                                  '{"question":1,"proof":2,"charge":4}'])
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model, granularity="semantic",
                               person="Bo")
        self.assertEqual([n.event.records for n in result.nodes], [("1", "2", "3"), ("4", "5")])
        self.assertEqual(result.audit[0]["pattern"], "allocation")
        self.assertEqual(result.audit[0]["evidence"], {"question": "1", "proof": "2", "charge": "4"})

    def test_long_dispute_requotes_only_the_relevant_part_and_tracks_rejection(self):
        rows = [row(CHAT, "a", 0, "Ada　" + "x" * 230), row(CHAT, "b", 1, "Bo → Ada　reschedule?"),
                row(CHAT, "c", 2, "Ada　no")]
        model = Mock(side_effect=['{"objection":1,"remedy":2,"accepted":0,"rejected":3}', reply(1)])
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=model, person="Bo", granularity="semantic")
        self.assertEqual([n.event.kind for n in result.nodes], ["dispute", "proposal", "refusal"])
        self.assertNotIn("reschedule?", model.call_args.args[1])
        self.assertEqual(result.points()["quoted_nodes"], ["E002", "E003"])

    def test_generic_semantic_segmentation_and_safe_audit(self):
        rows = [row(CHAT, "a", 0, "outbound"), row(CHAT, "b", 1, "return")]
        result = extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=Mock(return_value=reply(1, 2)),
                               granularity="semantic")
        self.assertEqual([n.event.records for n in result.nodes], [("a",), ("b",)])
        self.assertEqual(result.audit[0]["split_before"], ["b"])
        with self.assertRaises(ExtractionError):
            extract_nodes(rows, allowed={CHAT}, zone=UTC, complete=Mock(), granularity="invalid")

    def test_date_only_is_preserved(self):
        rows = [Observation(Stream("bank"), "bank1", date(2026, 1, 1))]
        node = extract_nodes(rows, allowed={Stream("bank")}, zone=UTC, complete=Mock(return_value=reply(1)))
        self.assertEqual(node.points()["nodes"][0]["asof"], "2026-01-01")

    def test_missing_year_and_ambiguous_local_time(self):
        with self.assertRaises(ExtractionError):
            parse_time("12-27 10:00:00", None, UTC)
        self.assertEqual(parse_time("01-01 12:00", 2026, UTC), NOW)
        with self.assertRaises(ExtractionError):
            parse_time("2026-11-01 01:30:00", None, ZoneInfo("America/New_York"))


class LocalExtractionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.config = build_default_config(self.path)
        self.source = self.path / "raw.json"
        self.packet = {"source": "synthetic", "records": [
            {"id": "record-z", "time": "12-27 12:30:00", "text": "private-raw"},
        ]}
        self.source.write_text(json.dumps(self.packet), encoding="utf8")
        self.args = ["events", "extract", "--source", "W=" + str(self.source), "--year", "2026", "--zone", "UTC"]
        config = patch("focusledger.commands.events_cmd.load_config", return_value=self.config)
        config.start()
        self.addCleanup(config.stop)

    def test_no_gold_and_no_masked_file_reads(self):
        bad = self.packet | {"reference": []}
        self.source.write_text(json.dumps(bad), encoding="utf8")
        with self.assertRaises(ExtractionError):
            read_sources(["W=" + str(self.source)], zone=UTC, year=2026, mask=set())
        with patch("focusledger.commands.events_cmd.local_completion") as factory, redirect_stdout(io.StringIO()) as buf:
            main(self.args + ["--mask", "W"])
        factory.assert_not_called()
        self.assertEqual(json.loads(buf.getvalue())["nodes"], [])

    def test_default_cli_and_no_overwrite(self):
        dest = self.path / "points.json"
        with patch("focusledger.commands.events_cmd.local_completion", return_value=Mock(return_value=reply(1))) as make:
            main(self.args + ["--out", str(dest)])
            data = json.loads(dest.read_text(encoding="utf8"))
            self.assertEqual(data["nodes"][0]["refs"], ["record-z"])
            self.assertNotIn("private-raw", str(data))
            self.assertEqual(data["record_count"], 1)
            self.assertEqual(data["granularity"], "semantic")
            with self.assertRaises(SystemExit):
                main(self.args + ["--out", str(dest)])
            make.assert_called_once()
        self.assertFalse(self.config.database_path.exists())

    def test_day_keeps_only_requested_stream_fields(self):
        timeline = {"unavailable": [], "timed": [], "day_only": [
            {"id": "b", "source": "bank", "account": "p", "amount": "-30", "currency": "USD",
             "day": "2026-01-01", "description": "never-send"},
            {"id": "c", "source": "bank", "account": "work", "amount": "100", "day": "2026-01-01"}]}
        model = Mock(return_value=reply(1))
        with patch("focusledger.commands.events_cmd.personal_timeline.show", return_value=timeline), \
                patch("focusledger.commands.events_cmd.local_completion", return_value=model), \
                redirect_stdout(io.StringIO()) as out:
            main(["events", "extract", "--day", "2026-01-01", "--bank", "p", "--zone", "UTC"])
        rows = json.loads(model.call_args.args[1])["records"]
        self.assertEqual(rows, [[1, "2026-01-01", {"amount": "-30", "currency": "USD"}]])
        self.assertEqual(json.loads(out.getvalue())["nodes"][0]["refs"], ["b"])

    def test_llama_truncation_never_publishes_partial_result(self):
        dest = self.path / "points.json"
        response = {"choices": [{"message": {"content": reply(1)}, "finish_reason": "length"}]}
        with patch.object(llm, "_http_post", return_value=json.dumps(response)) as post:
            with self.assertRaisesRegex(SystemExit, "limit reached"):
                main(self.args + ["--llama-url", "http://127.0.0.1:1234", "--model", "k2", "--out", str(dest)])
        self.assertFalse(dest.exists())
        self.assertFalse(post.call_args.args[1]["cache_prompt"])

    def test_bad_unicode_rejected_before_inference(self):
        self.packet["records"][0]["id"] = "\ud800"
        self.source.write_text(json.dumps(self.packet), encoding="utf8")
        with patch("focusledger.commands.events_cmd.local_completion") as factory:
            with self.assertRaises(SystemExit):
                main(self.args)
        factory.assert_not_called()

    def test_rules_cli_no_model_no_inference_and_raw_text_not_echoed(self):
        with patch("focusledger.commands.events_cmd.local_completion") as factory, redirect_stdout(io.StringIO()) as out:
            main(self.args + ["--granularity", "rules"])
        factory.assert_not_called()
        data = json.loads(out.getvalue())
        self.assertEqual(data["granularity"], "rules")
        self.assertIsNone(data["model"])
        self.assertEqual(data["calls"], 0)
        self.assertNotIn("private-raw", out.getvalue())

    def test_nonlocal_endpoint_not_contacted(self):
        with patch.object(llm, "_http_post") as post:
            for url in ["https://example.org", "http://localhost@example.org", "http://localhost:1234/redirect"]:
                with self.assertRaises(ExtractionError):
                    local_completion(self.config, model="test", llama_url=url)
            post.assert_not_called()

    def test_ollama_remote_entry_rejected(self):
        with patch.object(llm, "_http_get", return_value='{"models":[{"name":"m"}]}'), \
                patch.object(llm, "_http_post", return_value='{"remote_host":"remote"}') as post:
            with self.assertRaises(ExtractionError):
                local_completion(self.config, model="m")
            self.assertEqual(post.call_count, 1)
            self.assertTrue(post.call_args.args[0].endswith("/api/show"))

    def test_fresh_messages_without_tools_or_history(self):
        with patch.object(llm, "_http_get", return_value='{"models":[{"name":"m"}]}'), \
                patch.object(llm, "_http_post", side_effect=["{}", '{"message":{"content":"one"}}',
                                                           '{"message":{"content":"two"}}']) as post:
            complete = local_completion(self.config, model="m")
            self.assertEqual(complete("instructions", "stream-one"), "one")
            self.assertEqual(complete("instructions", "stream-two"), "two")
            data = post.call_args.args[1]
            self.assertNotIn("tools", data)
            self.assertEqual(len(data["messages"]), 2)
            self.assertNotIn("stream-one", str(data))

    def test_server_error_body_is_not_reported(self):
        with patch.object(llm, "_http_post", side_effect=llm.LlmUnavailable("private-raw")):
            with self.assertRaises(SystemExit) as exc:
                main(self.args + ["--model", "local", "--llama-url", "http://127.0.0.1:1234"])
        self.assertNotIn("private-raw", str(exc.exception))
