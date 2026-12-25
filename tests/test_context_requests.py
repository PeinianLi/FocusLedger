"""Golden requests at the llm.chat boundary, including activity semantics and per-app overlap."""
import argparse
import hashlib
import itertools
import json
import tempfile
import unittest
import uuid
from contextlib import ExitStack, closing
from dataclasses import asdict, replace
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from focusledger.config import build_default_config, save_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import analyst, bench, conversations, llm, mcp, mcp_client, memory, search
from test_bench import Scripted, answer, fixture_embeddings, tool_call


FIXTURE = Path(__file__).with_name("fixtures") / "context_requests.json"


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


class FixtureClock(datetime):
    @classmethod
    def now(cls, tz=None):
        # SQLite indexes conversation turns by local calendar date.
        local_noon = cls(2026, 6, 1, 12)
        return local_noon.astimezone(tz) if tz else local_noon


def recording(reply, calls):
    def chat(config, messages, **options):
        cfg = config.to_json_dict()
        for name in ("database_path", "log_path"):
            cfg[name] = Path(cfg[name]).relative_to(config.data_dir).as_posix()
        cfg["data_dir"] = "<temporary ledger>"
        # Snapshot now: the loop appends to this same messages list after chat returns.
        request = json.loads(canonical(dict(config=cfg, messages=messages, options=options)))
        first = request["messages"][0]
        if first["role"] == "system":
            first["content"] = first["content"].replace(f"Today is {date.today()}. ", "Today is <today>. ")
        calls.append(request)
        return reply(config, messages, **options)
    return chat


def capture_requests():
    """Replay the same synthetic inputs through the production loop in either checkout."""
    calls = {}
    with ExitStack() as setup:
        root = Path(setup.enter_context(tempfile.TemporaryDirectory()))
        ids = itertools.count()
        def next_id():
            return uuid.uuid5(uuid.NAMESPACE_OID, str(next(ids)))
        for module in (uuid, memory, conversations):
            setup.enter_context(patch.object(module, "uuid4", next_id))
        setup.enter_context(patch.object(conversations, "datetime", FixtureClock))
        setup.enter_context(patch.object(llm, "model_capabilities", return_value=("completion", "tools")))
        setup.enter_context(patch.object(llm, "embed", fixture_embeddings))
        # A loaded test machine must still finish indexing the same synthetic days.
        setup.enter_context(patch.object(search, "_BUDGET", 120.0))
        cfg = replace(build_default_config(root), device_id="fixture", platform="nt", language="en")
        save_config(cfg)
        conn = setup.enter_context(closing(connect(cfg.database_path)))
        apply_migrations(conn)
        days = bench.build_synthetic_ledger(conn, seed=7)
        cases = bench.build_cases(conn, cfg, days)
        conn.commit()
        catalogue = {case.id: digest({**asdict(case), "needs": sorted(case.needs)}) for case in cases}
        cases = [case for case in cases if case.category != "context"]
        assert len(cases) == 53

        def replay(label, case, language="en", mode="native", **options):
            recorded = calls[label] = []
            reference = bench.ReferenceModel([case], language)
            if mode == "text":
                # These cases each use one read. Reply using the actual text protocol.
                (name, args), = case.reference_calls
                reply = Scripted(answer(json.dumps({"tool": name, "arguments": args})),
                                 answer(case.reference_answer))
            else:
                reply = reference
            with patch.object(llm, "chat", recording(reply, recorded)):
                row, = bench.run_bench(conn, replace(cfg, language=language), ["reference"], [case],
                                       language=language, tool_mode=mode, **options)
            assert row.passed and not row.skipped and not row.wrote, (label, row.failures(), row.error)

        for language in ("en", "zh"):
            for case in cases:
                replay(f"native/{language}/{case.id}", case, language)
        single_reads = [c for c in cases if c.category == "lookup" and len(c.reference_calls) == 1]
        assert len(single_reads) >= 5
        for case in single_reads[:5]:
            replay(f"text/en/{case.id}", case, mode="text")
        for level in ("minimal", "standard", "full"):
            with mcp_client.start_server(root, level) as client:
                tools = tuple(replace(mcp.PUBLIC_BY_NAME[t["name"]], description=t["description"],
                                      parameters=t["inputSchema"]) for t in client.list_tools())
                instructions = client.result("server/discover")["instructions"]
                eligible = bench.served_over_mcp(cases, level, cfg)
                for case in eligible[:3]:
                    replay(f"mcp/{level}/{case.id}", case, execute=client.run_tool,
                           public_tools=tools, public_instructions=instructions)

        retries = {
            "no-tools": [answer("Ready."), answer('{"tool":"list_days","arguments":{}}'), answer("Done.")],
            "ungrounded": [tool_call("list_days", {}), answer("There were 987654 hours."), answer("Done.")],
            "round-limit": [tool_call("list_days", {}), answer("Done.")],
        }
        for name, replies in retries.items():
            recorded = calls[f"retry/{name}"] = []
            with patch.object(llm, "chat", recording(Scripted(*replies), recorded)):
                result = analyst.analyze(conn, replace(cfg, memory_enabled=False), "Summarize tracked days.",
                                         model="reference", tool_mode="text" if name == "no-tools" else "native",
                                         think=False, num_ctx=8192, timeout=42,
                                         max_rounds=1 if name == "round-limit" else 4)
            assert len(recorded) == len(replies)
            assert result.stop_reason == ("round_limit" if name == "round-limit" else "answered")
            assert len(result.corrections) == (0 if name == "round-limit" else 1)
        def direct(label, question, replies, config, **options):
            recorded = calls[label] = []
            with patch.object(llm, "chat", recording(Scripted(*replies), recorded)):
                analyst.analyze(conn, config, question, model="reference", tool_mode="native", **options)
            return recorded

        off = replace(cfg, memory_enabled=False)
        history = [{"question": f"Question {i}?", "answer": f"Answer {i}."} for i in range(6)]
        previous = direct("history/six-turns", "Summarize.", [tool_call("list_days", {}), answer("Done.")],
                          off, history=history)
        sent_history = previous[0]["messages"][1:-1]
        assert [m["content"] for m in sent_history] == [v for turn in history[-4:] for v in turn.values()]
        direct("retry/empty-answer", "Summarize.", [answer(""), tool_call("list_days", {}), answer("Done.")], off)

        # Keep the text short so only the entry-count threshold can select a subset.
        for i in range(61):
            file = "agreements" if i == 0 else "notes"
            memory.apply(conn, cfg, {"op": "add", "file": file, "text": f"Entry {i}."}, by="user")
        many = direct("memory/over-sixty", "Which days are tracked?",
                      [tool_call("list_days", {}), answer("Done."), answer("[]")], cfg)
        prompt = many[0]["messages"][0]["content"]
        assert "Entry 0." in prompt and prompt.count('"Entry ') < 61
        assert len(json.loads(many[-1]["messages"][-1]["content"])["entries"]) == 61
    return catalogue, calls


def fingerprints(calls):
    """Separate hashes identify the scenario and part of the request that changed."""
    parts = {"system": [], "messages": [], "tools": [], "options": [], "config": []}
    for call in calls:
        parts["system"].append(call["messages"][0])
        parts["messages"].append(call["messages"][1:])
        options = call["options"].copy()
        parts["tools"].append({"tools": options.pop("tools")} if "tools" in options else {})
        parts["options"].append(options)
        parts["config"].append(call["config"])
    return {"calls": len(calls), **{key: digest(values) for key, values in parts.items()}}


def record_fixture(path):
    catalogue, scenarios = capture_requests()
    snapshot = {"cases": catalogue, "requests": {k: fingerprints(v) for k, v in scenarios.items()}}
    path.write_text(json.dumps(snapshot, sort_keys=True, indent=2) + "\n", encoding="utf-8")


class ContextRequestTests(unittest.TestCase):
    def test_requests_match_recorded_contract(self):
        baseline = json.loads(FIXTURE.read_text(encoding="utf-8"))
        catalogue, scenarios = capture_requests()
        self.assertEqual(catalogue, baseline["cases"])
        self.assertEqual(scenarios.keys(), baseline["requests"].keys())
        for name, calls in scenarios.items():
            for part, value in fingerprints(calls).items():
                with self.subTest(scenario=name, part=part):
                    self.assertEqual(value, baseline["requests"][name][part])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Record context request fingerprints on a synthetic ledger.")
    parser.add_argument("--record", type=Path, required=True, metavar="FILE")
    record_fixture(parser.parse_args().record)
