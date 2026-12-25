"""Result records shared by the harness and its consumers."""

from __future__ import annotations

from dataclasses import dataclass, field

from focusledger.services.changes import Proposal


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, object]
    seconds: float
    result: dict[str, object]


@dataclass
class AnalysisResult:
    question: str
    model: str
    answer: str
    stop_reason: str
    rounds: int
    seconds: float
    tool_mode: str = "native"
    tool_calls: list[ToolCall] = field(default_factory=list)
    ungrounded_numbers: list[str] = field(default_factory=list)
    corrections: list[str] = field(default_factory=list)
    thinking: list[str] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)
    prompt_tokens: int = 0
    output_tokens: int = 0
    memory_changes: list[dict] = field(default_factory=list)
    memory_notices: list[str] = field(default_factory=list)
    memory_prompt_tokens: int = 0
    memory_output_tokens: int = 0
    memory_seconds: float = 0.0
    turn_id: str | None = None

    def to_json_dict(self) -> dict[str, object]:
        return {
            "question": self.question,
            "model": self.model,
            "answer": self.answer,
            "stop_reason": self.stop_reason,
            "tool_mode": self.tool_mode,
            "rounds": self.rounds,
            "seconds": round(self.seconds, 1),
            "tool_calls": [
                {"name": c.name, "arguments": c.arguments, "seconds": round(c.seconds, 2),
                 "result": c.result}
                for c in self.tool_calls
            ],
            "ungrounded_numbers": self.ungrounded_numbers,
            "corrections": self.corrections,
            "thinking": self.thinking,
            "proposals": [p.to_json_dict() for p in self.proposals],
            "prompt_tokens": self.prompt_tokens,
            "output_tokens": self.output_tokens,
            "memory_changes": self.memory_changes,
            "memory_notices": self.memory_notices,
            "memory_prompt_tokens": self.memory_prompt_tokens,
            "memory_output_tokens": self.memory_output_tokens,
            "memory_seconds": round(self.memory_seconds, 3),
        }
