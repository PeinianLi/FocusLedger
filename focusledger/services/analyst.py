"""Public analyst API. Assemble context once, execute a bounded tool loop and persist the checked answer."""

from __future__ import annotations

import time
from dataclasses import dataclass, replace
from sqlite3 import Connection
from typing import Callable

from focusledger.services import context, conversations, memory_curator
from focusledger.services import llm as llm_service
from focusledger.services.changes import Proposal
from focusledger.services.context import MAX_HISTORY_TURNS
from focusledger.services.harness.dispatch import ToolDispatcher
from focusledger.services.harness.facts import (
    FOCUS_BLOCK_MINUTES,
    MAX_RANGE_DAYS,
    UNKNOWN_APP,
    DayFacts,
    Ledger,
    ToolError,
    _gaps,
    _utc,
    tracked_dates,
)
from focusledger.services.harness.grounding import ungrounded_numbers
from focusledger.services.harness.memory import remember
from focusledger.services.harness.protocol import _NATIVE_TOOL_CALLS, TOOL_MODES, resolve_tool_mode
from focusledger.services.harness.response import _answer_issue, finalize
from focusledger.services.harness.runtime import run_rounds
from focusledger.services.harness.tools import (
    TOOLS,
    TOOLS_BY_NAME,
    WRITE_TOOLS,
    Tool,
    run_tool,
    tool_app_usage,
    tool_compare_ranges,
    tool_correct_category,
    tool_day_summary,
    tool_deliverables,
    tool_hourly_profile,
    tool_list_days,
    tool_mark_absent,
    tool_range_summary,
    tool_search,
    tool_timeline,
)
from focusledger.services.harness.types import AnalysisResult, ToolCall
from focusledger.services.mcp_privacy import OTHER_APP, OTHER_SITE

__all__ = [
    "AnalysisResult", "DEFAULT_EVAL_QUESTIONS", "DEFAULT_NUM_CTX", "DEFAULT_ROUNDS", "DayFacts",
    "EvalQuestion", "EvalRow", "FOCUS_BLOCK_MINUTES", "Ledger", "MAX_CORRECTIONS",
    "MAX_HISTORY_TURNS", "MAX_RANGE_DAYS", "OTHER_APP", "OTHER_SITE", "TOOLS", "TOOLS_BY_NAME",
    "TOOL_MODES", "Tool", "ToolCall", "ToolError", "UNKNOWN_APP", "WRITE_TOOLS",
    "_NATIVE_TOOL_CALLS", "_answer_issue", "_gaps", "_utc", "analyst_model", "analyze",
    "llm_service", "memory_curator", "resolve_tool_mode", "run_eval", "run_tool", "tool_app_usage",
    "tool_compare_ranges", "tool_correct_category", "tool_day_summary", "tool_deliverables",
    "tool_hourly_profile", "tool_list_days", "tool_mark_absent", "tool_range_summary",
    "tool_search", "tool_timeline", "tracked_dates", "ungrounded_numbers",
]


DEFAULT_ROUNDS = 8
DEFAULT_NUM_CTX = 16384
# How often an answer is sent back: for skipping the tools, or for numbers no
# tool returned. Small models do both; one pointed retry usually fixes it.
MAX_CORRECTIONS = 2


def analyst_model(config) -> str:
    return str(getattr(config, "llm_analyst_model", "") or getattr(config, "llm_model", ""))


def analyze(
    conn: Connection,
    config,
    question: str,
    *,
    model: str | None = None,
    think: bool | None = None,
    max_rounds: int = DEFAULT_ROUNDS,
    num_ctx: int = DEFAULT_NUM_CTX,
    timeout: float | None = None,
    tool_mode: str = "auto",
    history: list[dict[str, str]] | None = None,
    conversation_id: str | None = None,
    allow_search: bool = True,
    public_tools: tuple[Tool, ...] | None = None,
    public_instructions: str = "",
    on_tool_call: Callable[[ToolCall], None] | None = None,
    on_thinking: Callable[[str], None] | None = None,
    on_proposal: Callable[[Proposal], None] | None = None,
    execute: Callable[[Ledger, str, dict[str, object]], dict[str, object]] | None = None,
) -> AnalysisResult:
    """Let the local model answer ``question`` by calling the tools above.

    ``tool_mode`` is "native" (Ollama's tool-calling API), "text" (the model
    writes a JSON call into its reply) or "auto", which picks per model.
    ``history`` holds earlier ``{"question", "answer"}`` turns of the same
    conversation, so a follow-up such as "mark that day" can be resolved.
    With a conversation ID, read history from the ledger and save the final
    answer. Activity changes still require approval.
    ``execute`` stands in for ``run_tool``, for a caller that needs to see what
    the model does when a tool misbehaves.
    Raises ``llm_service.LlmUnavailable`` when the model cannot be used.
    """
    model = model or analyst_model(config)
    if conversation_id is not None:
        history = conversations.recent_turns(conn, conversation_id, MAX_HISTORY_TURNS)
    timeout = timeout or max(float(getattr(config, "llm_timeout_seconds", 120)), 300.0)
    recalled = []
    if conversation_id and allow_search and public_tools is None and not context.asks_about_memory(question):
        recalled = conversations.recall_questions(conn, conversation_id, question, MAX_HISTORY_TURNS)
    mode = resolve_tool_mode(config, model, tool_mode, timeout)
    ledger = Ledger(conn, config)
    request = context.assemble(
        ledger, config, question, history, mode=mode, allow_search=allow_search,
        tools=TOOLS, public_tools=public_tools, public_instructions=public_instructions, recalled=recalled,
    )
    messages = request.messages
    prose = public_tools is None and conversations.wants_prose(conn, conversation_id, question, history)
    if prose:
        messages[0]["content"] += ("\nUser prefers a conversational answer in plain prose. No tables, headings, "
                                   "tool names or raw field names. Use short paragraphs, not the prior format.")
    result = AnalysisResult(question, model, "", "no_answer", 0, 0.0, tool_mode=mode)
    started = time.perf_counter()
    public_names = None if public_tools is None else frozenset(tool.name for tool in public_tools)
    dispatcher = ToolDispatcher(ledger, execute or run_tool, allow_search, public_names)
    run_rounds(
        config, result, request, dispatcher, think=think, max_rounds=max_rounds, num_ctx=num_ctx,
        timeout=timeout, prose=prose, max_corrections=MAX_CORRECTIONS, on_tool_call=on_tool_call,
        on_proposal=on_proposal, on_thinking=on_thinking,
    )
    finalize(result, request, prose=prose, public=public_tools is not None)
    remember(conn, config, result, request, conversation_id, timeout)
    result.seconds = time.perf_counter() - started
    return result


# --------------------------------------------------------------------------
# evaluation
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class EvalQuestion:
    text: str
    expect_tools: tuple[str, ...]


DEFAULT_EVAL_QUESTIONS = (
    EvalQuestion("我有记录的最近 7 天，时间主要花在了哪些类别和应用上？", ("range_summary",)),
    EvalQuestion("我有记录的最后一天都做了什么？哪段时间最专注？", ("day_summary", "timeline")),
    EvalQuestion(
        "把最近 7 个有记录的日子和再往前 7 个有记录的日子对比，游戏时间和有效时间有什么变化？",
        ("compare_ranges",),
    ),
    EvalQuestion("一天里我通常哪几个小时最专注？", ("hourly_profile",)),
    EvalQuestion("我总共在 Chrome 上花了多少时间，其中有效时间占多少？", ("app_usage",)),
)


@dataclass
class EvalRow:
    model: str
    index: int
    question: EvalQuestion
    result: AnalysisResult | None
    error: str | None = None

    @property
    def answered(self) -> bool:
        return bool(self.result and self.result.answer)

    @property
    def used_expected_tool(self) -> bool:
        used = {c.name for c in self.result.tool_calls} if self.result else set()
        return bool(used & set(self.question.expect_tools))


def run_eval(
    conn: Connection,
    config,
    models: list[str],
    questions: tuple[EvalQuestion, ...] | list[EvalQuestion] = DEFAULT_EVAL_QUESTIONS,
    *,
    on_row: Callable[[EvalRow], None] | None = None,
    **options,
) -> list[EvalRow]:
    # Evaluation prompts are fixtures, not statements by the user.
    config = replace(config, memory_enabled=False)
    rows: list[EvalRow] = []
    for model in models:
        for index, question in enumerate(questions, start=1):
            try:
                result = analyze(conn, config, question.text, model=model, allow_search=False, **options)
                row = EvalRow(model, index, question, result)
            except llm_service.LlmUnavailable as exc:
                row = EvalRow(model, index, question, None, str(exc))
            rows.append(row)
            if on_row:
                on_row(row)
    return rows
