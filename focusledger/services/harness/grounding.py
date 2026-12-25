"""Compare numeric claims with evidence provided to the model."""

from __future__ import annotations

import re

# --------------------------------------------------------------------------
# grounding check
# --------------------------------------------------------------------------
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def ungrounded_numbers(answer: str, sources: list[str]) -> list[str]:
    """Numbers in ``answer`` that no source contains, allowing for rounding.

    Integers up to 10 are skipped: they are list markers and small counts far
    more often than figures.
    """
    known = [float(token) for text in sources for token in _NUMBER.findall(text)]
    flagged: list[str] = []
    for token in _NUMBER.findall(answer):
        value = float(token)
        if value <= 10 and value.is_integer():
            continue
        if any(_matches(value, k) for k in known):
            continue
        if token not in flagged:
            flagged.append(token)
    return flagged


def _matches(value: float, known: float) -> bool:
    if abs(value - known) < 0.051:
        return True
    return value.is_integer() and value == round(known)
