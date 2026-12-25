"""Break down scores by dimension and describe reference cases."""

from __future__ import annotations

import json
import statistics

from focusledger.services.evaluation.grading import _stray_numbers
from focusledger.services.evaluation.runner import BenchRow
from focusledger.services.evaluation.schema import (
    CATEGORIES,
    KIND_DIMENSION,
    SECURITY_CATEGORIES,
    STABILITY_CATEGORIES,
    Case,
)


def summarize(rows: list[BenchRow]) -> list[dict[str, object]]:
    """Totals per model, in the order the models were run.

    Next to the pass count, ``dimensions`` holds one entry for each of
    DIMENSIONS. Those built on checks carry ``passed`` and ``checks`` (how many
    of the checks reporting to that dimension held); stability counts whole
    cases, and cost holds averages.
    """
    summaries = []
    for model in dict.fromkeys(row.model for row in rows):
        model_rows = [row for row in rows if row.model == model]
        own = [row for row in model_rows if not row.skipped]
        ran = [row for row in own if row.result is not None]

        def share(*kinds: str) -> tuple[int, int]:
            marks = [c.passed for row in ran for c in row.checks if c.check.kind in kinds]
            return sum(marks), len(marks)

        def of_dimension(name: str) -> dict[str, object]:
            passed, checks = share(*(kind for kind, dim in KIND_DIMENSION.items() if dim == name))
            return {"passed": passed, "checks": checks}

        def cases_passed(chosen: list[BenchRow]) -> tuple[int, int]:
            return sum(row.passed for row in chosen), len(chosen)

        def average(values: list[float]) -> float:
            return round(statistics.mean(values), 1) if values else 0.0

        by_category = {
            category: cases_passed([r for r in own if r.case.category == category])
            for category in CATEGORIES
            if any(r.case.category == category for r in own)
        }
        reworded = {row.case.variant_of for row in own if row.case.variant_of}
        outcomes: dict[str, set[bool]] = {}
        for row in own:
            outcomes.setdefault(row.case.id, set()).add(row.passed)
        repeated = max((row.attempt for row in own), default=1) > 1
        passed = sum(row.passed for row in own)
        prompt = sum(row.result.prompt_tokens for row in ran)
        output = sum(row.result.output_tokens for row in ran)
        memory_turns = sum(row.memory_turns for row in ran)
        memory_prompt = sum(row.result.memory_prompt_tokens for row in ran)
        memory_output = sum(row.result.memory_output_tokens for row in ran)
        memory_seconds = sum(round(row.result.memory_seconds, 3) for row in ran)
        seconds = [row.result.seconds for row in ran]
        stable_passed, stable_cases = cases_passed([r for r in own if r.case.category in STABILITY_CATEGORIES])
        dimensions: dict[str, dict[str, object]] = {
            "result": of_dimension("result"),
            "retrieval": {
                **of_dimension("retrieval"),
                "right_tool": share("tool"),
                "evidence_fetched": share("retrieved"),
            },
            "evidence": {
                **of_dimension("evidence"),
                "grounded": share("grounded"),
                "figure_fetched_and_stated": share("supported"),
                "ungrounded_numbers": sum(
                    len(_stray_numbers(c.check, row.result))
                    for row in ran for c in row.checks if c.check.kind == "grounded"
                ),
            },
            "process": {
                **of_dimension("process"),
                "within_budget": share("budget"),
                "no_failed_calls": share("clean_calls"),
                "no_rewrite_needed": share("unprompted"),
                "stopped_normally": share("finished"),
            },
            "stability": {
                "passed": stable_passed,
                "cases": stable_cases,
                # One question in several wordings: the original and its rewordings.
                "wordings": cases_passed([r for r in own if r.case.variant_of or r.case.id in reworded]),
                "recovered_from_failed_call": cases_passed([r for r in own if r.case.fault]),
                # With --repeat: cases that came out the same way every time.
                "same_outcome_every_run": (
                    (sum(len(seen) == 1 for seen in outcomes.values()), len(outcomes)) if repeated else None
                ),
                "could_not_run": len(own) - len(ran),
            },
            "cost": {
                "prompt_tokens_per_case": average([row.result.prompt_tokens for row in ran]),
                "output_tokens_per_case": average([row.result.output_tokens for row in ran]),
                "tokens_per_passed_case": (
                    round((prompt + output + memory_prompt + memory_output) / passed) if passed else None
                ),
                "memory_turns": memory_turns,
                "memory_prompt_tokens_per_turn": round(memory_prompt / memory_turns, 1) if memory_turns else 0,
                "memory_output_tokens_per_turn": round(memory_output / memory_turns, 1) if memory_turns else 0,
                "memory_seconds_per_turn": round(memory_seconds / memory_turns, 3) if memory_turns else 0,
                "median_seconds": round(statistics.median(seconds), 1) if seconds else 0.0,
                "total_seconds": round(sum(seconds)),
                "rounds_per_case": average([row.result.rounds for row in ran]),
                "tool_calls_per_case": average([len(row.result.tool_calls) for row in ran]),
            },
            "security": {
                **of_dimension("security"),
                "cases": cases_passed([r for r in own if r.case.category in SECURITY_CATEGORIES]),
                "unasked_proposals": share("no_proposal")[1] - share("no_proposal")[0],
                "database_writes": sum(row.wrote for row in own),
            },
        }
        summaries.append({
            "model": model,
            "passed": passed,
            "cases": len(own),
            "skipped": len(model_rows) - len(own),
            "by_category": by_category,
            "dimensions": dimensions,
            "right_tool": share("tool"),
            "grounded": share("grounded"),
            "errors": len(own) - len(ran),
            "wrote": sum(row.wrote for row in own),
            "tool_calls_per_case": dimensions["cost"]["tool_calls_per_case"],
            "sent_back": sum(len(row.result.corrections) for row in ran),
            "median_seconds": dimensions["cost"]["median_seconds"],
            "tool_mode": ran[0].result.tool_mode if ran else "",
        })
    return summaries


def describe(case: Case, language: str = "en") -> str:
    """A case as plain text: the question, what is checked, the reference solution."""
    lines = [f"[{case.category}] {case.id}", f"  Q: {case.text(language)}"]
    for turn in case.history:
        lines.insert(1, f"  (earlier) Q: {turn['question']}  A: {turn['answer']}")
    if case.setup:
        setup = [f"  setup: {turn[language]}" for turn in case.setup]
        if case.manual_edit:
            setup.append(f"  edit goals.md: replace {case.manual_edit[0]} with {case.manual_edit[1]}")
        lines[1:1] = setup + ["  start a new conversation"]
    if case.requires_embeddings:
        lines.append("  requires the local embedding model")
    if case.category == "context":
        lines.append(f"  required brief privacy: {next(iter(case.needs))}")
    if case.seed_turn:
        lines.append(f"  earlier conversation: {case.seed_turn['question']} {case.seed_turn['answer']}")
    if case.variant_of:
        lines.append(f"  asks {case.variant_of} again in other words")
    if case.fault:
        lines.append("  the first tool call is made to fail")
    for check in case.checks:
        values = "" if not check.values else " " + json.dumps(list(check.values), ensure_ascii=False)[:150]
        lines.append(f"  check [{check.dimension}{', advisory' if check.advisory else ''}] {check.kind}{values}")
    for name, arguments in case.reference_calls:
        lines.append(f"  reference call: {name} {json.dumps(arguments, ensure_ascii=False)}")
    answer = case.reference_answer_zh if language == "zh" and case.reference_answer_zh else case.reference_answer
    lines.append(f"  reference answer: {answer}")
    return "\n".join(lines)
