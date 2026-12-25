"""Model conversation loop for one question."""

from __future__ import annotations

import re
from typing import Callable

from focusledger.services import context
from focusledger.services import llm as llm_service
from focusledger.services.harness.dispatch import ToolDispatcher
from focusledger.services.harness.grounding import ungrounded_numbers
from focusledger.services.harness.protocol import _requested_calls, _strip_thinking
from focusledger.services.harness.response import _answer_issue
from focusledger.services.harness.types import AnalysisResult


def run_rounds(config, result: AnalysisResult, request: context.RequestContext, dispatcher: ToolDispatcher, *,
               think: bool | None, max_rounds: int, num_ctx: int, timeout: float, prose: bool,
               max_corrections: int, on_tool_call: Callable | None, on_proposal: Callable | None,
               on_thinking: Callable | None) -> None:
    """Drive native or text tool calls, with a bounded final answer and correction budget."""
    model, question, mode = result.model, result.question, result.tool_mode
    messages = request.messages
    schemas = [tool.schema() for tool in request.tools]

    def ask(with_tools: bool) -> dict[str, object]:
        reply = llm_service.chat(
            config, messages, model=model,
            tools=schemas if with_tools and mode == "native" else None,
            think=think, num_ctx=num_ctx, timeout=timeout,
        )
        result.rounds += 1
        result.prompt_tokens += int(reply.get("prompt_eval_count") or 0)
        result.output_tokens += int(reply.get("eval_count") or 0)
        message: dict[str, object] = reply["message"]  # type: ignore[assignment]
        # Thinking arrives in its own field, or inside <think> in older templates.
        thought = "\n".join(
            part.strip()
            for part in [str(message.get("thinking") or ""),
                         *re.findall(r"<think>(.*?)</think>", str(message.get("content") or ""), re.DOTALL)]
            if part.strip()
        )
        if thought:
            result.thinking.append(thought)
            if on_thinking:
                on_thinking(thought)
        return message

    for _ in range(max_rounds):
        message = ask(with_tools=True)
        calls = _requested_calls(message, mode)
        if not calls:
            answer = _strip_thinking(str(message.get("content") or ""))
            if not answer:
                messages.append({"role": "user", "content": context.FINAL_ANSWER_REQUEST})
                continue
            correction = None
            if not result.tool_calls and not request.direct_memory_answer:
                reminder = context.NO_TOOLS_CORRECTION
                if mode == "text":
                    reminder += context.TEXT_MODE_REMINDER
                correction = ("answered without calling a tool", reminder)
            else:
                stray = ungrounded_numbers(answer, request.grounding_sources(question, result.tool_calls))
                if stray:
                    correction = (
                        f"numbers not from any tool: {', '.join(stray)}",
                        context.GROUNDING_CORRECTION.format(numbers=", ".join(stray)),
                    )
            if not correction and dispatcher.public_names is None and not result.proposals:
                correction = _answer_issue(answer, prose)
            if correction and len(result.corrections) < max_corrections:
                result.corrections.append(correction[0])
                messages.append({"role": "assistant", "content": answer})
                messages.append({"role": "user", "content": correction[1]})
                continue
            result.answer, result.stop_reason = answer, "answered"
            break
        echo: dict[str, object] = {"role": "assistant", "content": str(message.get("content") or "")}
        if mode == "native":
            echo["tool_calls"] = message.get("tool_calls")
        messages.append(echo)
        for name, arguments in calls:
            content = dispatcher.record(result, name, arguments, on_tool_call, on_proposal)
            if mode == "native":
                messages.append({"role": "tool", "tool_name": name, "content": content})
            else:
                messages.append({"role": "user", "content": context.TEXT_TOOL_RESULT.format(name=name, content=content)})
    else:
        messages.append({
            "role": "user",
            "content": context.ROUND_LIMIT_REQUEST,
        })
        answer = _strip_thinking(str(ask(with_tools=False).get("content") or ""))
        result.answer, result.stop_reason = answer, ("round_limit" if answer else "no_answer")
