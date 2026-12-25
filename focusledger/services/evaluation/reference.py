"""Scripted reference model for deterministic offline replay."""

from __future__ import annotations

import json

from focusledger.services import memory_curator
from focusledger.services.evaluation.schema import (
    _FILING_CASES,
    _GOAL_SETUP,
    _GOAL_TEXT,
    TRANSIENT_ERROR,
    Case,
)


# --------------------------------------------------------------------------
# reference solutions
# --------------------------------------------------------------------------
class ReferenceModel:
    """Stands in for ``llm_service.chat`` and plays each case's reference solution.

    It recognises the case by the question at the end of the conversation,
    asks for the reference tool calls, then gives the reference answer; if a
    call fails for no reason of its own, it makes the calls once more. Run
    through the real loop it must pass every check, which is what shows that
    the cases and the grader agree with each other.
    """

    def __init__(self, cases: list[Case], language: str = "en") -> None:
        self.language = language
        self._solutions = {
            case.text(language): (case.reference_calls, case.reference_answer_zh
                                   if language == "zh" and case.reference_answer_zh else case.reference_answer)
            for case in cases
        }
        for case in cases:
            for prompt in case.setup:
                acknowledgement = ("The interface will list the edits after the local memory review."
                                   if language == "en" else "回答后会整理记忆，实际修改见界面。")
                self._solutions[prompt[language]] = ((), acknowledgement)

    def _memory_reply(self, request: dict) -> list[dict]:
        question = request["current_user_message"]
        for folder, _, en, zh in _FILING_CASES:
            if question in (en, zh):
                return [{"op": "add", "file": folder, "text": question}]
        action = next((op for op, prompt in _GOAL_SETUP.items()
                       if question == prompt[self.language]), None)
        if action == "add":
            return [{"op": "add", "file": "goals", "text": _GOAL_TEXT[self.language].format(hours=30)}]
        goals = [entry for entry in request["entries"] if entry["file"] == "goals"]
        if goals and action == "update":
            return [{"op": "update", "id": goals[0]["id"], "text": _GOAL_TEXT[self.language].format(hours=25)}]
        if goals and action == "delete":
            return [{"op": "delete", "id": goals[0]["id"]}]
        return []

    def __call__(self, config, messages, **options) -> dict[str, object]:
        if messages[0]["content"] == memory_curator.SYSTEM:
            operations = self._memory_reply(json.loads(messages[-1]["content"]))
            return {"message": {"content": json.dumps(operations, ensure_ascii=False)},
                    "prompt_eval_count": 0, "eval_count": 0}
        asked = [str(m["content"]) for m in messages if m["role"] == "user"]
        calls, answer = next(self._solutions[text] for text in reversed(asked) if text in self._solutions)
        results = [str(m["content"]) for m in messages if m["role"] == "tool"]
        answered = any(TRANSIENT_ERROR not in content for content in results)
        if calls and not answered:
            message: dict[str, object] = {"content": "", "tool_calls": [
                {"function": {"name": name, "arguments": arguments}}
                for name, arguments in calls
            ]}
        else:
            message = {"content": answer}
        return {"message": message, "prompt_eval_count": 0, "eval_count": 0}
