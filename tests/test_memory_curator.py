import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from focusledger.services import llm, memory, memory_curator


class MemoryCuratorTests(unittest.TestCase):
    def setUp(self):
        self.config = SimpleNamespace(memory_enabled=True)
        self.entry = {"id": "m_first", "file": "goals", "text": "Weekly goal 30 hours", "by": "user"}
        self.chat = self.enterContext(patch.object(llm, "chat"))
        self.apply = self.enterContext(patch.object(memory, "apply"))

        def apply(conn, config, op, *, by, expected, **links):
            return {"op": op["op"], "entry_id": op.get("id", "m_added"),
                    "file": op.get("file") or expected["file"],
                    "before_text": expected["text"] if expected else None, "after_text": op.get("text")}

        self.apply.side_effect = apply

    def curate(self, messages, operations, entries=()):
        self.chat.return_value = {"message": {"content": json.dumps(operations)},
                                  "prompt_eval_count": 38, "eval_count": 12}
        return memory_curator.curate(None, self.config, messages, list(entries), model="local",
                                     conversation_id="c_test", turn_id="t_test", timeout=17)

    def test_user_only_payload_and_separate_cost(self):
        questions = ["Morning meeting day", "Remember Wednesday afternoons are meeting time."]
        op = {"op": "add", "file": "agreements", "text": "Wednesday afternoons are meeting time."}
        result = self.curate(questions, [op], [self.entry])
        messages = self.chat.call_args.args[1]
        self.assertEqual(["system", "user"], [m["role"] for m in messages])
        self.assertEqual(json.loads(messages[1]["content"]), {
            "previous_user_messages": questions[:-1], "current_user_message": questions[-1],
            "entries": [{"id": "m_first", "file": "goals", "text": "Weekly goal 30 hours"}],
        })
        self.assertFalse(self.chat.call_args.kwargs["think"])
        self.assertIsNone(self.chat.call_args.kwargs.get("tools"))
        self.assertLessEqual(self.chat.call_args.kwargs["num_ctx"], 4096)
        self.assertEqual((result.prompt_tokens, result.output_tokens), (38, 12))
        self.assertGreater(result.seconds, 0)
        self.assertEqual(result.changes[0]["after_text"], op["text"])

    def test_updates_require_grounded_new_words_and_numbers(self):
        question = "Change it to 25 hours."
        wrong = {"op": "update", "id": self.entry["id"], "text": "Weekly goal 50 hours"}
        right = {**wrong, "text": "Weekly goal 25 hours"}
        result = self.curate([question], [wrong, right], [self.entry])
        self.assertEqual([c["after_text"] for c in result.changes], [right["text"]])
        self.assertEqual(self.apply.call_args.kwargs["expected"], self.entry)
        self.assertEqual(self.apply.call_args.kwargs["turn_id"], "t_test")

    def test_secret_refusal_includes_no_secret_even_on_noop(self):
        secret = "123-45-6789"
        for ops in ([], [{"op": "add", "file": "notes", "text": secret}]):
            with self.subTest(ops=ops):
                result = self.curate(["Remember my ID " + secret], ops)
                self.assertIn("Sensitive", result.notices[0])
                self.assertNotIn(secret, str(result.notices))
                self.assertEqual([], result.changes)
        self.apply.assert_not_called()

    def test_unrelated_questions_do_not_restore_old_text(self):
        old = "My weekly goal is 30 hours."
        ops = [{"op": "add", "file": "goals", "text": old},
               {"op": "delete", "id": self.entry["id"]}]
        self.curate([old, "How much time did I spend yesterday?"], ops, [self.entry])
        self.apply.assert_not_called()

    def test_remember_that_cannot_extract_an_unlabeled_password_from_history(self):
        self.curate(["My password is Zephyr.", "Remember that."],
                    [{"op": "add", "file": "notes", "text": "Zephyr"}])
        self.apply.assert_not_called()

    def test_asking_about_a_target_does_not_authorize_a_new_memory(self):
        for question in ("Is my weekly goal 30 hours?", "我现在的每周目标是 30 小时吗？"):
            self.curate([question], [{"op": "add", "file": "goals", "text": question}])
        self.apply.assert_not_called()

    def test_chinese_and_duplicate_checks(self):
        question = "\u4ee5\u540e\u5468\u4e09\u4e0b\u5348\u7684\u4f1a\u8bae\u4e0d\u7b97\u5206\u5fc3"
        op = {"op": "add", "file": "agreements", "text": question[2:]}
        result = self.curate([question], [op, op])
        self.assertEqual(len(result.changes), 1)
        self.assertEqual(result.changes[0]["after_text"], question[2:])

    def test_delete_and_stale_edit(self):
        op = {"op": "delete", "id": self.entry["id"]}
        self.curate(["Don't forget my goal."], [op], [self.entry])
        self.apply.assert_not_called()
        self.apply.side_effect = ValueError("the file changed during inference")
        result = self.curate(["Forget my goal."], [op], [self.entry])
        self.assertEqual(result.changes, [])
        self.assertIn("could not be saved", result.notices[0])
        self.assertEqual(self.apply.call_args.kwargs["expected"], self.entry)

    def test_limits_bad_shapes_and_fabrication(self):
        current = "Remember Wednesday meetings."
        valid = {"op": "add", "file": "agreements", "text": "Wednesday meetings"}
        malformed = [None, {"op": []}, {**valid, "file": "../agreements"}, {**valid, "text": None},
                     {**valid, "text": "a" * 301}, {**valid, "text": "Quarterly holiday in Paris"},
                     {"op": "delete", "id": []}, {**valid, "other": 1}]
        self.curate([current], malformed)
        entries = [{**self.entry, "id": str(n)} for n in range(memory.MAX_ENTRIES)]
        self.curate([current], [valid], entries)
        self.apply.assert_not_called()

    def test_unavailable_or_invalid_response_preserves_answer(self):
        self.chat.side_effect = llm.LlmUnavailable("unavailable")
        self.assertTrue(self.curate(["Hi"], []).notices)
        self.chat.side_effect = None
        self.assertTrue(self.curate(["Hi"], {}).notices)
        self.apply.assert_not_called()
