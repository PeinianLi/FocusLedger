from unittest import TestCase
from unittest.mock import Mock

from focusledger.services.harness.dispatch import ToolDispatcher
from focusledger.services.harness.protocol import _requested_calls


class HarnessTests(TestCase):
    def test_public_tool_scope_is_checked_before_execution(self):
        handler = Mock(return_value={})
        dispatcher = ToolDispatcher(Mock(), handler, False, frozenset({"list_days"}))
        for name in ("search", "correct_category", "day_summary"):
            self.assertIn("error", dispatcher.invoke(name, {}))
        handler.assert_not_called()

    def test_empty_reads_are_cached_but_failures_and_proposals_are_not(self):
        handler = Mock(side_effect=[{"error": "retry"}, {}, {"proposal": 1}, {"proposal": 2}])
        dispatcher = ToolDispatcher(Mock(), handler, True, None)
        self.assertIn("error", dispatcher.invoke("list_days", {}))
        self.assertEqual(dispatcher.invoke("list_days", {}), {})
        self.assertEqual(dispatcher.invoke("list_days", {}), {})
        for n in (1, 2):
            self.assertEqual(dispatcher.invoke("mark_absent", {}), {"proposal": n})
        self.assertEqual(handler.call_count, 4)

    def test_bad_native_calls_do_not_run_with_default_arguments(self):
        for calls in ["bad", 7, [None], [{"function": "bad"}],
                      [{"function": {"name": "list_days", "arguments": "invalid"}}]]:
            with self.subTest(calls=calls):
                self.assertEqual(_requested_calls({"tool_calls": calls}, "native"), [])
        self.assertEqual(_requested_calls({"tool_calls": [{"function": {"name": "list_days"}}]}, "native"),
                         [("list_days", {})])
        self.assertEqual(_requested_calls({"content": '{"tool":"list_days","arguments":[]}'}, "text"), [])
