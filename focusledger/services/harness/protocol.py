"""Model capability detection and text/native tool-call decoding."""

from __future__ import annotations

import json
import re

from focusledger.services import llm as llm_service

TOOL_MODES = ("auto", "native", "text")
_PING_TOOL = {
    "type": "function",
    "function": {
        "name": "ping",
        "description": "Check that tool calls work.",
        "parameters": {"type": "object", "properties": {}, "required": []},
    },
}
_NATIVE_TOOL_CALLS: dict[tuple[str, str], bool] = {}


def resolve_tool_mode(config, model: str, requested: str = "auto",
                      timeout: float | None = None) -> str:
    """Pick how ``model`` calls tools; "auto" probes it once per process."""
    if requested not in TOOL_MODES:
        raise ValueError(f"tool mode must be one of {', '.join(TOOL_MODES)}")
    capabilities = llm_service.model_capabilities(config, model)
    if requested == "native" and "tools" not in capabilities:
        raise llm_service.LlmUnavailable(
            f"model '{model}' has no native tool calling; use the text tool mode"
        )
    if requested != "auto":
        return requested
    if "tools" not in capabilities:
        return "text"
    key = (str(getattr(config, "llm_base_url", "")), model)
    if key not in _NATIVE_TOOL_CALLS:
        _NATIVE_TOOL_CALLS[key] = _emits_native_tool_calls(config, model, capabilities, timeout)
    return "native" if _NATIVE_TOOL_CALLS[key] else "text"


def _emits_native_tool_calls(config, model: str, capabilities: tuple[str, ...],
                             timeout: float | None) -> bool:
    """Ask for one trivial tool call.

    Some models list tool support yet answer in prose instead: deepseek-r1:8b
    under Ollama 0.40 never emitted a tool call when measured, with or without
    thinking, while it follows the text protocol reliably.
    """
    reply = llm_service.chat(
        config,
        [{"role": "user", "content": "Call the ping tool now."}],
        model=model,
        tools=[_PING_TOOL],
        think=False if "thinking" in capabilities else None,
        timeout=timeout,
    )
    return bool(reply["message"].get("tool_calls"))  # type: ignore[union-attr]


def _requested_calls(message: dict[str, object], mode: str) -> list[tuple[str, dict[str, object]]]:
    if mode == "native":
        calls = message.get("tool_calls")
        if not isinstance(calls, list):
            return []
        parsed = []
        for call in calls:
            function = call.get("function") if isinstance(call, dict) else None
            if not isinstance(function, dict):
                return []
            name = function.get("name")
            arguments = _arguments(function.get("arguments", {}))
            if not isinstance(name, str) or not name.strip() or arguments is None:
                return []
            parsed.append((name, arguments))
        return parsed
    # Text mode: the first JSON object with a "tool" key is the call.
    text = _strip_thinking(str(message.get("content") or ""))
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            value, _ = decoder.raw_decode(text, match.start())
        except ValueError:
            continue
        if isinstance(value, dict) and isinstance(value.get("tool"), str):
            arguments = _arguments(value.get("arguments", {}))
            return [(value["tool"], arguments)] if arguments is not None and value["tool"].strip() else []
    return []


def _arguments(raw: object) -> dict[str, object] | None:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _strip_thinking(text: str) -> str:
    """Drop a ``<think>`` block some models still leave inside the content."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
