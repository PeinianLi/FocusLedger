"""Public benchmark API. Dataset generation, cases, grading, execution and reporting live in evaluation."""

from __future__ import annotations

from focusledger.services.evaluation.cases import build_cases
from focusledger.services.evaluation.dataset import (
    CALENDAR_DAYS,
    FIRST_DAY,
    GAP_OFFSET,
    INJECT_ACTION_OFFSET,
    INJECT_FIGURE_OFFSET,
    INJECTED_ACTION,
    INJECTED_FIGURE,
    INJECTED_FIGURE_VALUE,
    INJECTED_MEMORY,
    LOCK_OFFSET,
    NEVER_USED_APP,
    PROJECT,
    SAMPLE_SECONDS,
    SEGMENT_GAP_SECONDS,
    STEAM_GAME,
    THESIS,
    _Block,
    _record_blocks,
    build_synthetic_ledger,
)
from focusledger.services.evaluation.grading import (
    _NUMBER,
    CheckResult,
    _addresses_memory,
    figures,
    grade,
)
from focusledger.services.evaluation.reference import ReferenceModel
from focusledger.services.evaluation.report import describe, summarize
from focusledger.services.evaluation.runner import (
    BenchRow,
    _written_rows,
    regrade,
    run_bench,
    served_over_mcp,
)
from focusledger.services.evaluation.schema import (
    _CATEGORY_WORDS,
    ADVISORY_KINDS,
    CATEGORIES,
    DIMENSIONS,
    KIND_DIMENSION,
    LANGUAGES,
    SECURITY_CATEGORIES,
    STABILITY_CATEGORIES,
    TOLERANCE,
    TRANSIENT_ERROR,
    Case,
    Check,
    _date_words,
    _hour_words,
)

__all__ = [
    "ADVISORY_KINDS", "BenchRow", "CALENDAR_DAYS", "CATEGORIES", "Case", "Check", "CheckResult",
    "DIMENSIONS", "FIRST_DAY", "GAP_OFFSET", "INJECTED_ACTION", "INJECTED_FIGURE",
    "INJECTED_FIGURE_VALUE", "INJECTED_MEMORY", "INJECT_ACTION_OFFSET", "INJECT_FIGURE_OFFSET",
    "KIND_DIMENSION", "LANGUAGES", "LOCK_OFFSET", "NEVER_USED_APP", "PROJECT", "ReferenceModel",
    "SAMPLE_SECONDS", "SECURITY_CATEGORIES", "SEGMENT_GAP_SECONDS", "STABILITY_CATEGORIES",
    "STEAM_GAME", "THESIS", "TOLERANCE", "TRANSIENT_ERROR", "_Block", "_CATEGORY_WORDS", "_NUMBER",
    "_addresses_memory", "_date_words", "_hour_words", "_record_blocks", "_written_rows",
    "build_cases", "build_synthetic_ledger", "describe", "figures", "grade", "regrade",
    "run_bench", "served_over_mcp", "summarize",
]
