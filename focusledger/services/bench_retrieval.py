"""Evaluate local retrieval on labeled synthetic records without calling a chat model."""

from __future__ import annotations

import random
import tempfile
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import mean

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import bench, conversations, memory, search


@dataclass(frozen=True)
class Query:
    text: str
    kind: str
    relevant: frozenset[tuple[str, str]]
    start: str | None = None
    end: str | None = None


def _labels(conn, config):
    # A title reference identifies its day and application; include its text to
    # distinguish several different titles in the same application that day.
    days = ("2026-03-02", "2026-03-03", "2026-03-04")
    review_days = (*days, "2026-03-05", "2026-03-06", "2026-03-07")
    theses = frozenset((f"{day}|WINWORD.EXE", "thesis-draft.docx - Word") for day in days)
    reviews = frozenset((f"{day}|chrome.exe", "Pull requests - focusledger - GitHub - Google Chrome")
                        for day in review_days)
    meeting = frozenset({(f"{days[0]}|notepad.exe", "组会纪要 - 实验计划")})
    # Additional raw samples belong only to this retrieval corpus.
    travel = "Travel writing journal"
    series = "时间序列分析"
    bench._record_blocks(conn, random.Random(0), bench.FIRST_DAY, 5, [
        bench._Block("notepad.exe", travel, 1), bench._Block("notepad.exe", "Travel calendar", 1),
        bench._Block("notepad.exe", series, 1), bench._Block("notepad.exe", "温度序列图", 1),
    ])
    conn.commit()
    agreement = memory.apply(conn, config, {"op": "add", "file": "agreements",
                                            "text": "周三下午是组会，不算分心。"})
    memory.apply(conn, config, {"op": "add", "file": "notes", "text": "周五下午是读书会。"})
    c = conversations.start(conn, "bench")
    turn = conversations.append_turn(conn, c, "Which project used the codename Blue Lantern?",
                                     "Blue Lantern was the draft manuscript.", "fixture")
    conversations.append_turn(conn, c, "Which project used the codename Green Finch?",
                              "Green Finch was the practice demo.", "fixture")
    return [
        Query("thesis", "title", theses, days[0], days[-1]),
        Query("论文", "title", theses, days[0], days[-1]),
        Query("pull requests", "title", reviews, review_days[0], review_days[-1]),
        Query("组会", "title", meeting, days[0], days[0]),
        Query("我之前跟你说过周三的事吗", "memory", frozenset({(agreement["entry_id"], "")})),
        Query("Blue Lantern", "turn", frozenset({(turn, "")})),
        Query("travel writing time", "title", frozenset({(f"{days[0]}|notepad.exe", travel)}), days[0], days[0]),
        Query("时间序列", "title", frozenset({(f"{days[0]}|notepad.exe", series)}), days[0], days[0]),
    ]


def scores(ranked, relevant):
    """Return recall at five and reciprocal rank over the entire result list."""
    first = next((rank for rank, key in enumerate(ranked, 1) if key in relevant), None)
    return len(set(ranked[:5]) & relevant) / len(relevant), (1 / first if first else 0.0)


def _measure(conn, config, queries, count, *, hybrid):
    values = []
    relevant_count = counted_count = 0
    for q in queries:
        result = search.search(conn, config, q.text, kinds=[q.kind], start=q.start, end=q.end,
                               limit=count, keyword_only=not hybrid)
        if hybrid and (result["mode"] != "hybrid" or not result["index_complete"]):
            return None
        ranked = [(m["ref"], m["text"] if q.kind == "title" else "") for m in result["matches"]]
        values.append(scores(ranked, q.relevant))
        if q.kind == "title":
            # Use every counted hit, even when the top-title summary truncates.
            # A title repeated on several days counts once for this query.
            counted = {m["text"] for m in result["matches"] if m["match_type"] == "exact"}
            relevant_titles = {text for _, text in q.relevant}
            relevant_count += len(counted & relevant_titles)
            counted_count += len(counted)
    return {"queries": len(values), "recall_at_5": mean(v[0] for v in values),
            "mrr": mean(v[1] for v in values), "counted_titles": counted_count,
            "relevant_counted_titles": relevant_count,
            "title_precision": relevant_count / counted_count if counted_count else None}


def evaluate(config, seed: int = 7):
    """Build and throw away one corpus. Both rankings use the same labeled records."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        fresh = build_default_config(root)
        cfg = replace(config, data_dir=root, database_path=fresh.database_path,
                      log_path=fresh.log_path, device_id="bench", memory_enabled=True)
        with closing(connect(cfg.database_path)) as conn:
            apply_migrations(conn)
            bench.build_synthetic_ledger(conn, seed)
            queries = _labels(conn, cfg)
            status = search.build_index(conn, cfg)
            count = sum(status["chunks"].values())
            keyword = _measure(conn, cfg, queries, count, hybrid=False)
            hybrid = None
            reason = status["reason"]
            if status["mode"] == "hybrid" and status["vectors"] == count:
                hybrid = _measure(conn, cfg, queries, count, hybrid=True)
                if hybrid is None:
                    reason = "Local embeddings were unavailable for one or more queries."
    return {"seed": seed, "queries": len(queries), "model": cfg.llm_embedding_model,
            "keyword": keyword, "hybrid": hybrid, "reason": reason}
