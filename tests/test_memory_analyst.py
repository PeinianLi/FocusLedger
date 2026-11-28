import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import analyst, conversations, llm, memory, memory_curator


class AnalystMemoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = build_default_config(Path(temp.name))
        self.conn = connect(self.config.database_path)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)
        self.enterContext(patch.object(llm, "model_capabilities", return_value=("tools",)))

    def test_memory_only_turns_respond_directly_and_still_check_new_numbers(self):
        for msg in ("我现在的每周目标是多少", "What weekly target am I using now?",
                    "How many effective hours did I log, and what is my weekly goal?"):
            self.assertEqual(memory_curator.reply_guidance(msg), "")
        self.assertFalse(memory_curator.asks_about_memory("Did I meet my weekly goal?"))
        for msg in ("我现在的每周目标是多少", "What weekly target am I using now?"):
            self.assertTrue(memory_curator.asks_about_memory(msg))
        request = "Remember my weekly goal is 30 hours."
        for message in (request, "请记住我的目标。", "Please forget my weekly target.",
                        "Could you please remember my project name?"):
            self.assertTrue(memory_curator.reply_guidance(message))
        for message in ("Remember my goal. How many hours did I log yesterday?",
                        "请记住我的目标，再帮我查一下昨天的记录。"):
            self.assertFalse(memory_curator.reply_guidance(message))
        with patch.object(llm, "chat", side_effect=[
            {"message": {"content": "I will review your goal of 9876 hours."}},
            {"message": {"content": "I will review your 30 hour goal for memory."}},
            {"message": {"content": "[]"}},
        ]):
            result = analyst.analyze(self.conn, self.config, request, tool_mode="native")
        self.assertEqual(result.corrections, ["numbers not from any tool: 9876"])
        self.assertEqual(result.tool_calls, [])
        self.assertEqual(result.ungrounded_numbers, [])

    def test_complete_memory_can_answer_a_lookup_but_mixed_activity_still_needs_tools(self):
        memory.apply(self.conn, self.config, {"op": "add", "file": "goals", "text": "Weekly target: 41 hours."})
        with patch.object(llm, "chat", side_effect=[
            {"message": {"content": "Your goal is 41 hours."}}, {"message": {"content": "[]"}},
        ]):
            hit = analyst.analyze(self.conn, self.config, "What is my weekly goal?", tool_mode="native")
        self.assertEqual((hit.tool_calls, hit.corrections, hit.ungrounded_numbers), ([], [], []))
        with patch.object(llm, "chat", side_effect=[
            {"message": {"content": "You reached your goal."}},
            {"message": {"tool_calls": [{"function": {"name": "list_days", "arguments": {}}}]}},
            {"message": {"content": "There are no tracked days."}}, {"message": {"content": "[]"}},
        ]):
            mixed = analyst.analyze(self.conn, self.config, "Did I meet my weekly goal?", tool_mode="native")
        self.assertEqual(mixed.corrections, ["answered without calling a tool"])
        self.assertEqual([c.name for c in mixed.tool_calls], ["list_days"])

    def test_only_user_questions_and_current_memory_reach_curation(self):
        cid = conversations.start(self.conn, "cli")
        for n in range(6):
            conversations.append_turn(self.conn, cid, f"My prior question {n}", "old-answer-marker", "model")
        memory.apply(self.conn, self.config, {"op": "add", "file": "goals", "text": "Target is 83 hours."})
        calls = []

        def chat(config, messages, **kwargs):
            calls.append((list(messages), kwargs))
            if len(calls) == 1:
                return {"message": {"tool_calls": [{"function": {"name": "list_days", "arguments": {}}}]}}
            if len(calls) == 2:
                return {"message": {"content": "83 hours. final-answer-marker.", "thinking": "thinking-marker"}}
            return {"message": {"content": "[]"}, "prompt_eval_count": 53, "eval_count": 2}

        with patch.object(llm, "chat", chat):
            result = analyst.analyze(self.conn, self.config, "current-user-marker", conversation_id=cid,
                                     tool_mode="native", execute=lambda *args: {"title": "tool-title-marker"})
        self.assertIn("Target is 83 hours.", calls[0][0][0]["content"])
        self.assertEqual((result.ungrounded_numbers, result.corrections, result.memory_changes), ([], [], []))
        self.assertEqual((result.memory_prompt_tokens, result.memory_output_tokens), (53, 2))
        self.assertGreater(result.memory_seconds, 0)
        self.assertEqual(len(calls), 3)
        messages, kwargs = calls[-1]
        self.assertFalse(kwargs["think"])
        self.assertFalse(kwargs.get("tools"))
        only_input = json.dumps(messages, ensure_ascii=False)
        for present in ("My prior question 0", "My prior question 5", "current-user-marker", "Target is 83 hours."):
            self.assertIn(present, only_input)
        for excluded in ("old-answer-marker", "final-answer-marker", "thinking-marker", "tool-title-marker"):
            self.assertNotIn(excluded, only_input)

    def test_disabled_memory_never_opens_files_or_calls_curator(self):
        cfg = replace(self.config, memory_enabled=False)
        with (patch.object(memory, "entries", side_effect=AssertionError("memory was read")),
              patch.object(analyst.memory_curator, "curate", side_effect=AssertionError("curator ran")),
              patch.object(llm, "chat", return_value={"message": {"content": "Finished."}})):
            result = analyst.analyze(self.conn, cfg, "Remember my meeting", tool_mode="native")
        self.assertFalse((cfg.data_dir / "memory").exists())
        self.assertEqual((result.memory_changes, result.memory_prompt_tokens), ([], 0))


class LocalModelTests(unittest.TestCase):
    def test_ollama_rejects_external_urls_and_remote_models(self):
        for remote in ("https://ollama.example", "http://127.fake.example", "file:///example"):
            with self.assertRaises(llm.LlmUnavailable):
                llm._opener(remote)
        with (patch.object(llm, "_http_post", side_effect=AssertionError("cloud model queried")),
              self.assertRaises(llm.LlmUnavailable)):
            llm.model_capabilities(build_default_config(), "example:cloud")
        with (patch.object(llm, "_http_post", return_value='{"remote_host":"external"}'),
              self.assertRaises(llm.LlmUnavailable)):
            llm.model_capabilities(build_default_config(), "remote-alias")
