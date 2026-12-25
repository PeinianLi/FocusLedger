"""Save the final answer and curate memory from eligible user statements."""

from __future__ import annotations

from sqlite3 import Connection

from focusledger.services import context, conversations, memory_curator
from focusledger.services.harness.types import AnalysisResult


def remember(conn: Connection, config, result: AnalysisResult, request: context.RequestContext,
             conversation_id: str | None, timeout: float) -> None:
    question, model = result.question, result.model
    turn_id = None
    if result.answer:
        if conversation_id is not None:
            turn_id = conversations.append_turn(conn, conversation_id, question, result.answer, model)
            result.turn_id = turn_id
        if request.memory_error:
            result.memory_notices.append(request.memory_error)
        elif config.memory_enabled:
            if conversation_id is None:
                questions = [str(t["question"]) for t in request.earlier] + [question]
            else:
                questions = conversations.questions_through(conn, conversation_id, turn_id)
            curated = memory_curator.curate(
                conn, config, questions, request.saved_entries, model=model, conversation_id=conversation_id,
                turn_id=turn_id, timeout=timeout,
            )
            result.memory_changes = curated.changes
            result.memory_notices = curated.notices
            result.memory_prompt_tokens = curated.prompt_tokens
            result.memory_output_tokens = curated.output_tokens
            result.memory_seconds = curated.seconds
