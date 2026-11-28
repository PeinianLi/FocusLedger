import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import analyst, conversations


class ConversationAnalystTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cfg = replace(build_default_config(Path(temp.name)), memory_enabled=False)
        self.conn = connect(self.cfg.database_path)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)

    def ask(self, **options):
        messages_seen = []

        def reply(config, messages, **kwargs):
            messages_seen.append(list(messages))
            if messages[-1]["role"] == "user":
                return {"message": {"tool_calls": [{"function": {"name": "list_days", "arguments": {}}}]}}
            return {"message": {"content": "Finished.", "thinking": "private intermediate text"}}

        with (mock.patch.object(analyst.llm_service, "chat", reply),
              mock.patch.object(analyst.llm_service, "model_capabilities", return_value=("tools",))):
            analyst.analyze(self.conn, self.cfg, "Continue.", tool_mode="native", **options)
        return messages_seen[0]

    def test_persisted_history_takes_precedence_and_contains_only_finished_turns(self):
        cid = conversations.start(self.conn, "cli")
        for i in range(6):
            conversations.append_turn(self.conn, cid, f"Question {i}", "A", "old-model")
        messages = self.ask(conversation_id=cid, history=[{"question": "ignored", "answer": "ignored"}])
        questions = [m["content"] for m in messages if m["role"] == "user"]
        self.assertEqual(questions, [f"Question {i}" for i in range(2, 6)] + ["Continue."])
        latest, = conversations.recent_turns(self.conn, cid, 1)
        self.assertEqual((latest["question"], latest["answer"], latest["model"]),
                         ("Continue.", "Finished.", self.cfg.llm_analyst_model))

    def test_anonymous_call_uses_supplied_history_and_saves_no_turn(self):
        messages = self.ask(history=[{"question": "Previous", "answer": "Reply"}])
        self.assertEqual(messages[1:3], [{"role": "user", "content": "Previous"},
                                        {"role": "assistant", "content": "Reply"}])
        self.assertEqual(conversations.list_conversations(self.conn, 10), [])
