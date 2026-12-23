"""Derive local memory edits from user statements and existing memory entries."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from sqlite3 import Connection
from time import perf_counter

from focusledger.services import llm, memory
from focusledger.services.context import (
    CURATOR_SYSTEM as SYSTEM,
    _LASTING,
    _REMEMBER,
    _SENSITIVE,
    asks_about_memory,
    reply_guidance as reply_guidance,  # Re-export for callers of the original API.
)

LOGGER = logging.getLogger(__name__)

_REFER_BACK = re.compile(
    r"\b(?:remember|save|store|memorize)\s+(?:that|this|it|what I (?:said|told))"
    r"(?:\s+(?:one|point|detail|for later))?[.!?\s]*$|(?:记住|记下|保存)(?:这|那|上面|刚才)", re.I,
)
_FORGET = re.compile(
    r"\b(?:forget|erase|remove|delete|stop remembering|no longer remember)\b|"
    r"忘掉|忘记|删掉|删除|清除|不用记|不再记|别再记|不要记", re.I,
)
_NEGATED_FORGET = re.compile(r"\b(?:do not|don't|never) (?:forget|delete|erase|remove)\b|不要忘|别忘", re.I)
_FILE_WORDS = {"goals": "goal goals target 目标", "notes": "note notes 笔记",
               "agreements": "rule rules agreement agreements 约定 口径",
               "preferences": "preference preferences 偏好"}
_TERMS = re.compile(r"[\u3400-\u9fff]|[^\W_]+", re.UNICODE)
_FILLER = frozenset("a an the is are of to and or my me i we our it that this as in on for please "
                    "remember save store user user's you your".split()) | set("的了这那是我请把记住")
_SECRET_NOTICE = "Sensitive information such as passwords, keys and ID numbers cannot be saved to memory."


@dataclass
class Curation:
    changes: list[dict] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    prompt_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


def _terms(text: str) -> set[str]:
    # Separate Han characters even where they adjoin a Latin word or a number.
    separated = re.sub(r"([\u3400-\u9fff])", r" \1 ", text.casefold())
    return set(_TERMS.findall(separated)) - _FILLER


def _grounded(text: str, current: str, previous: list[str], original: str) -> bool:
    words = _terms(text)
    latest = _terms(current)
    # A short follow-up such as "remember that" must not turn a credential
    # from an earlier message into an unlabeled, apparently harmless note.
    previous = [message for message in previous if not _SENSITIVE.search(message)]
    sources = latest | _terms(original)
    back_reference = _REFER_BACK.search(current)
    if back_reference:
        for message in previous:
            sources.update(_terms(message))
    elif not (words - _terms(original)) & latest:
        return False
    # Avoid recording invented amounts even if the surrounding sentence overlaps.
    numbers = set(re.findall(r"\d+(?:\.\d+)?", text))
    evidence = [current, original] + (previous if back_reference else [])
    known = set(re.findall(r"\d+(?:\.\d+)?", " ".join(evidence)))
    return bool(words) and len(words & sources) / len(words) >= 0.6 and numbers <= known


def _requests_deletion(current, previous, original):
    if not _FORGET.search(current) or _NEGATED_FORGET.search(current):
        return False
    if re.search(r"\b(?:everything|all (?:saved )?memor(?:y|ies))\b|所有记忆|全部记忆", current, re.I):
        return True
    target = current
    if previous and re.search(r"\b(?:it|that|this)\b|这一条|那一条|刚才|这条|那条", current, re.I):
        target += " " + previous[-1]
    labels = _FILE_WORDS[original["file"]].split()
    terms = _terms(target)
    return (original["id"] in target or any(
        (label in target if not label.isascii() else label in terms) for label in labels
    ) or bool(_terms(original["text"]) & terms))


def _operation(raw, current, previous, known):
    if not isinstance(raw, dict):
        raise ValueError("Invalid operation shape.")
    action = raw.get("op")
    if action not in ("add", "update", "delete"):
        raise ValueError("Unknown operation.")
    keys = {"add": {"op", "file", "text"}, "update": {"op", "id", "text"}, "delete": {"op", "id"}}
    if set(raw) != keys[action]:
        raise ValueError("Unexpected operation fields.")
    original = None
    if action == "add":
        if raw["file"] not in memory.FILES or len(known) >= memory.MAX_ENTRIES:
            raise ValueError("Invalid memory file or entry limit reached.")
    else:
        original = known.get(raw["id"]) if isinstance(raw["id"], str) else None
        if original is None:
            raise ValueError("Unknown memory entry.")
    if action == "delete":
        if not _requests_deletion(current, previous, original):
            raise ValueError("The user did not request deletion.")
        return raw, original
    question_only = asks_about_memory(current) or (
        current.rstrip().endswith(("?", "？")) and not _REMEMBER.search(current) and not _LASTING.search(current)
    )
    if question_only and not re.search(r"[。!！]|\.\s+", current):
        raise ValueError("A one-off question is not a memory.")
    if not isinstance(raw["text"], str):
        raise ValueError("Invalid memory text.")
    text = " ".join(raw["text"].split())
    if not text or len(text) > memory.MAX_TEXT:
        raise ValueError("Invalid memory text length.")
    if _SENSITIVE.search(text) or _SENSITIVE.search(current):
        raise ValueError(_SECRET_NOTICE)
    if not _grounded(text, current, previous, original["text"] if original else ""):
        raise ValueError("Insufficient overlap with the user's words.")
    if any(" ".join(e["text"].split()).casefold() == text.casefold() for e in known.values()):
        raise ValueError("Duplicate memory.")
    return {**raw, "text": text}, original


def curate(conn: Connection, config, questions: list[str], entries: list[dict], *,
           model: str, conversation_id: str | None, turn_id: str | None,
           timeout: float | None = None) -> Curation:
    """Run a separate model call using only user messages and editable memory."""
    result = Curation()
    if not questions or not getattr(config, "memory_enabled", True):
        return result
    started = perf_counter()
    current = questions[-1]
    if _REMEMBER.search(current) and _SENSITIVE.search(current):
        result.notices.append(_SECRET_NOTICE)
    payload = {
        "previous_user_messages": questions[:-1],
        "current_user_message": current,
        "entries": [{k: e[k] for k in ("id", "file", "text")} for e in entries],
    }
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
    try:
        reply = llm.chat(config, messages, model=model, think=False, num_ctx=4096,
                         temperature=0, timeout=timeout)
        result.prompt_tokens = int(reply.get("prompt_eval_count") or 0)
        result.output_tokens = int(reply.get("eval_count") or 0)
        body = reply["message"]["content"].strip()
        fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", body, re.I | re.S)
        operations = json.loads(fenced[1] if fenced else body)
        if not isinstance(operations, list):
            raise ValueError("Expected an array.")
    except (llm.LlmUnavailable, KeyError, TypeError, AttributeError, ValueError):
        LOGGER.warning("Memory curation returned no usable operations.")
        result.notices.append("Memory could not be reviewed this turn.")
        operations = []
    known = {e["id"]: e for e in entries}
    for raw in operations:
        try:
            op, original = _operation(raw, current, questions[:-1], known)
        except ValueError as exc:
            # Validation errors are fixed strings and contain no user or model text.
            LOGGER.info("Rejected memory operation: %s", exc)
            if str(exc) == _SECRET_NOTICE and _SECRET_NOTICE not in result.notices:
                result.notices.append(_SECRET_NOTICE)
            continue
        try:
            change = memory.apply(conn, config, op, by="agent", expected=original,
                                  conversation_id=conversation_id, turn_id=turn_id)
        except (ValueError, OSError):
            LOGGER.warning("Could not apply a proposed memory edit.")
            notice = "A memory edit could not be saved. Check the current memory files."
            if notice not in result.notices:
                result.notices.append(notice)
            continue
        result.changes.append(change)
        key = change["entry_id"]
        if op["op"] == "delete":
            known.pop(key, None)
        else:
            known[key] = {"id": key, "file": change["file"], "text": change["after_text"]}
    result.seconds = perf_counter() - started
    return result
