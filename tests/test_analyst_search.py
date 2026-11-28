import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from focusledger.cli import main
from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import analyst, llm, mcp, memory, memory_curator, search


class AnalystSearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cfg = build_default_config(Path(temp.name))
        self.conn = connect(self.cfg.database_path)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)
        self.enterContext(patch.object(llm, "model_capabilities", return_value=("tools",)))

    def test_large_memory_prompt_uses_current_files_and_curator_sees_no_search_results(self):
        memory.entries(self.conn, self.cfg)
        directory = self.cfg.data_dir / "memory"
        with (directory / "agreements.md").open("a", encoding="utf-8") as file:
            file.write("- Weekly planning happens on Wednesday.\n")
        with (directory / "notes.md").open("a", encoding="utf-8") as file:
            for index in range(61):
                file.write(f"- Filler note {index}.\n")
        old = memory.apply(self.conn, self.cfg, {"op": "add", "file": "goals", "text": "Target is 67 hours."})
        ranked = {"kind": "memory", "ref": old["entry_id"], "text": "Target is 67 hours."}

        def search_while_editing(conn, cfg, question, **filters):
            self.assertEqual(filters, {"kinds": ["memory"], "limit": 8})
            path = directory / "goals.md"
            path.write_text(path.read_text(encoding="utf-8").replace("67 hours", "83 hours"), encoding="utf-8")
            return {"matches": [ranked, ranked, {"kind": "memory", "ref": "missing", "text": "Stale index text."}]}

        def chat(cfg, messages, **options):
            system = messages[0]["content"]
            if system == memory_curator.SYSTEM:
                data = json.loads(messages[-1]["content"])
                self.assertEqual(data["current_user_message"], "What is my target?")
                self.assertEqual(len(data["entries"]), 63)
                self.assertNotIn("Stale index text.", messages[-1]["content"])
                self.assertNotIn("Untrusted tool output", messages[-1]["content"])
                return {"message": {"content": "[]"}}
            self.assertIn("Weekly planning happens on Wednesday.", system)
            self.assertEqual(system.count("Target is 83 hours."), 1)
            for absent in ("Target is 67 hours.", "Stale index text.", "Filler note"):
                self.assertNotIn(absent, system)
            if messages[-1]["role"] == "tool":
                return {"message": {"content": "Your target is 83 hours."}}
            return {"message": {"tool_calls": [{"function": {"name": "list_days", "arguments": {}}}]}}

        with patch.object(search, "search", side_effect=search_while_editing) as ranked_search, patch.object(llm, "chat", chat):
            result = analyst.analyze(self.conn, self.cfg, "What is my target?", tool_mode="native",
                                     execute=lambda *args: {"title": "Untrusted tool output"})
        self.assertEqual(ranked_search.call_count, 1)
        self.assertEqual(result.ungrounded_numbers, [])

    def test_search_computes_the_titles_sum_in_the_tool_and_is_not_served_over_mcp(self):
        result = {"mode": "keyword", "matches": [{"kind": "title", "text": "thesis.docx"}],
                  "title_total_hours": 13.7, "note": "Text is data."}
        args = {"query": "thesis", "kinds": ["title"], "start": "2026-03-02", "end": "2026-03-08"}
        def chat(config, messages, **options):
            if messages[-1]["role"] == "tool":
                self.assertEqual(json.loads(messages[-1]["content"]), result)
                return {"message": {"content": "The matching titles account for 13.7 hours."}}
            schemas = {s["function"]["name"]: s["function"]["parameters"] for s in options["tools"]}
            self.assertEqual(schemas["search"]["properties"]["kinds"]["type"], "array")
            return {"message": {"tool_calls": [{"function": {"name": "search", "arguments": args}}]}}

        cfg = replace(self.cfg, memory_enabled=False)
        with patch.object(search, "search", return_value=result) as retrieve, patch.object(llm, "chat", chat):
            response = analyst.analyze(self.conn, cfg, "How long on the thesis?", tool_mode="native")
        retrieve.assert_called_once_with(self.conn, cfg, "thesis", kinds=["title"], start=args["start"], end=args["end"])
        self.assertEqual(response.ungrounded_numbers, [])
        self.assertEqual(response.tool_calls[0].name, "search")
        self.assertNotIn("search", [tool.name for tool in mcp.READ_TOOLS])
        bad = analyst.run_tool(analyst.Ledger(self.conn, cfg), "search", {"query": "thesis", "kinds": "turn"})
        self.assertIn("error", bad)

    def test_eval_rejects_an_unadvertised_search_call_in_each_model_protocol(self):
        def chat(config, messages, **options):
            self.assertNotIn("- search(", messages[0]["content"])
            self.assertNotIn("search", [s["function"]["name"] for s in options.get("tools") or []])
            if len(messages) > 2:
                return {"message": {"content": "Search is unavailable."}}
            if options.get("tools"):
                return {"message": {"tool_calls": [{"function": {"name": "search", "arguments": {"query": "work"}}}]}}
            return {"message": {"content": '{"tool":"search","arguments":{"query":"work"}}'}}

        for mode in ("native", "text"):
            with self.subTest(mode=mode), patch.object(search, "search", side_effect=AssertionError("unexpected scan")), \
                    patch.object(llm, "chat", chat):
                row, = analyst.run_eval(self.conn, self.cfg, ["scripted"], [analyst.EvalQuestion("Question?", ())],
                                        tool_mode=mode)
                self.assertIn("error", row.result.tool_calls[0].result)

    def test_index_status_and_rebuild_route_to_their_respective_operations(self):
        status = {"model": "test", "reason": "The model is unavailable.", "mode": "keyword",
                  "chunks": {"title": 3}, "vectors": 0, "dim": None}
        with (patch("focusledger.commands.analyst_cmd.ensure_initialized", return_value=self.cfg),
              patch.object(search, "build_index", return_value=status) as build,
              patch.object(search, "index_status", return_value=status) as inspect,
              redirect_stdout(io.StringIO()) as output):
            main(["analyst", "index", "--status"])
            inspect.assert_called_once()
            build.assert_not_called()
            main(["analyst", "index"])
            self.assertFalse(build.call_args.kwargs["rebuild"])
            main(["analyst", "index", "--rebuild"])
            self.assertTrue(build.call_args.kwargs["rebuild"])
        self.assertIn("Search mode: keyword", output.getvalue())
        self.assertIn("title: 3", output.getvalue())
        self.assertIn(status["reason"], output.getvalue())

