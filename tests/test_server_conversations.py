from __future__ import annotations

import http.client
import json
import tempfile
import threading
import time
import unittest
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import date
from pathlib import Path
from unittest import mock

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.server.app import create_server
from focusledger.services import analyst, conversations, llm


class ConversationApiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = replace(build_default_config(Path(directory.name)), memory_enabled=False)
        with closing(connect(self.config.database_path)) as conn:
            apply_migrations(conn)

    @contextmanager
    def server(self):
        with create_server(self.config, date.today()) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                yield server
            finally:
                server.shutdown()
                thread.join()

    def request(self, server, path, body=None):
        with closing(http.client.HTTPConnection(*server.server_address, timeout=5)) as client:
            client.request("POST" if body is not None else "GET", path,
                           body=json.dumps(body) if body is not None else None,
                           headers={"Content-Type": "application/json"})
            response = client.getresponse()
            return response.status, json.load(response)

    def ask(self, server, question, **fields):
        status, job = self.request(server, "/api/analyst/ask", {"question": question, **fields})
        self.assertEqual(status, 202, job)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            _, done = self.request(server, "/api/analyst/jobs/" + job["id"])
            if done["status"] != "running":
                self.assertEqual(done["status"], "done", done)
                self.assertEqual(job["conversation_id"], done["conversation_id"])
                return job["conversation_id"]
            time.sleep(0.01)
        self.fail("Analyst job timed out")

    def test_persisted_history_survives_a_restart_and_new_conversations_start_empty(self):
        seen = []

        def chat(config, messages, **kwargs):
            if messages[-1]["role"] == "tool":
                return {"message": {"content": "Answer."}}
            seen.append([m["content"] for m in messages if m["role"] != "system"])
            return {"message": {"tool_calls": [{"function": {"name": "list_days", "arguments": {}}}]}}

        legacy = [{"question": "An older question?", "answer": "An older answer."}]
        with mock.patch.object(llm, "chat", chat), mock.patch.object(analyst, "resolve_tool_mode", return_value="native"):
            with self.server() as server:
                status, blank = self.request(server, "/api/analyst/conversation")
                self.assertEqual((status, blank), (200, {"conversation_id": None, "turns": []}))
                cid = self.ask(server, "First?", history=legacy)
                self.ask(server, "Second?", conversation_id=cid, history=legacy)
            # Other sources and empty page sessions must not take over a new browser tab.
            with closing(connect(self.config.database_path)) as conn:
                for source in ("cli", "bench"):
                    other = conversations.start(conn, source)
                    conversations.append_turn(conn, other, "Private to this source?", "Yes.", "model")
                conversations.start(conn, "page")
            with self.server() as server:
                status, recovered = self.request(server, "/api/analyst/conversation")
                self.assertEqual(status, 200)
                self.assertEqual([(t["question"], t["answer"]) for t in recovered["turns"]],
                                 [("An older question?", "An older answer."), ("First?", "Answer."),
                                  ("Second?", "Answer.")])
                self.ask(server, "Which day?", conversation_id=recovered["conversation_id"])
                new_id = self.ask(server, "Fresh?")
                self.assertEqual(self.request(server, "/api/analyst/conversation")[1]["conversation_id"], new_id)
                self.assertEqual(self.request(server, "/api/analyst/conversation?id=" + cid)[1]["conversation_id"], cid)
                self.assertEqual(self.request(server, "/api/analyst/conversation?id=" + other)[0], 404)
        self.assertNotEqual(cid, new_id)
        self.assertEqual(seen[0], ["An older question?", "An older answer.", "First?"])
        self.assertEqual(seen[2], ["An older question?", "An older answer.", "First?", "Answer.",
                                   "Second?", "Answer.", "Which day?"])
        self.assertEqual(seen[3], ["Fresh?"])
        with closing(connect(self.config.database_path)) as conn:
            self.assertEqual([t["question"] for t in conversations.recent_turns(conn, cid, 10)],
                             ["An older question?", "First?", "Second?", "Which day?"])

    def test_invalid_or_deleted_conversation_is_rejected_before_a_job_starts(self):
        with self.server() as server:
            for cid, expected in [(42, 400), ("", 400), ("c_000000000000", 404)]:
                status, _ = self.request(server, "/api/analyst/ask",
                                         {"question": "Anything?", "conversation_id": cid})
                self.assertEqual(status, expected)
        with closing(connect(self.config.database_path)) as conn:
            self.assertEqual(conversations.list_conversations(conn), [])

