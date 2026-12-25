"""Per-request tool execution boundary and successful-read cache."""

from __future__ import annotations

import json
import time
from typing import Callable

from focusledger.services.harness.facts import Ledger
from focusledger.services.harness.tools import WRITE_TOOLS
from focusledger.services.harness.types import AnalysisResult, ToolCall


class ToolDispatcher:
    """Bounded to a single answer. Failed calls and proposals are never reused."""

    def __init__(self, ledger: Ledger, execute: Callable, allow_search: bool, public_names: frozenset[str] | None):
        self.ledger = ledger
        self.execute = execute
        self.allow_search = allow_search
        self.public_names = public_names
        self.seen: dict[str, dict[str, object]] = {}

    def invoke(self, name: str, arguments: dict[str, object]) -> dict[str, object]:
        if name == "search" and not self.allow_search:
            return {"error": "Content search is unavailable in this evaluation."}
        if self.public_names is not None and name not in self.public_names:
            return {"error": f"Tool '{name}' is not available in this session."}
        key = json.dumps([name, arguments], sort_keys=True)
        cacheable = name not in WRITE_TOOLS
        if cacheable and key in self.seen:
            return self.seen[key]
        output = self.execute(self.ledger, name, arguments)
        if cacheable and "error" not in output:
            self.seen[key] = output
        return output

    def record(self, result: AnalysisResult, name: str, arguments: dict[str, object],
               on_tool_call: Callable | None, on_proposal: Callable | None) -> str:
        tool_started = time.perf_counter()
        proposed = len(self.ledger.proposals)
        output = self.invoke(name, arguments)
        for proposal in self.ledger.proposals[proposed:]:
            result.proposals.append(proposal)
            if on_proposal:
                on_proposal(proposal)
        record = ToolCall(name, arguments, time.perf_counter() - tool_started, output)
        result.tool_calls.append(record)
        if on_tool_call:
            on_tool_call(record)
        return json.dumps(output, ensure_ascii=False)
