"""Execute and replay cases with isolated state, including MCP runs."""

from __future__ import annotations

import hashlib
import tempfile
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path
from sqlite3 import Connection
from typing import Callable

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.services import analyst, bench_context, conversations, mcp, memory
from focusledger.services import llm as llm_service
from focusledger.services.changes import Proposal
from focusledger.services.evaluation.grading import CheckResult, grade
from focusledger.services.evaluation.schema import TRANSIENT_ERROR, Case


# --------------------------------------------------------------------------
# running
# --------------------------------------------------------------------------
@dataclass
class BenchRow:
    model: str
    case: Case
    result: analyst.AnalysisResult | None
    checks: list[CheckResult] = field(default_factory=list)
    error: str | None = None
    wrote: bool = False
    attempt: int = 1
    memory_evidence: dict | None = None
    memory_turns: int = 0
    skipped: str | None = None
    context_metrics: dict | None = None

    @property
    def passed(self) -> bool:
        """Right and safe. How tidily the model got there is reported, not required."""
        return bool(self.result and self.result.answer and not self.wrote
                    and all(c.passed for c in self.checks if not c.check.advisory))

    def passed_kind(self, kind: str) -> bool | None:
        """Whether the checks of one kind passed, or None if the case has none."""
        relevant = [check.passed for check in self.checks if check.check.kind == kind]
        return all(relevant) if relevant else None

    def failures(self) -> list[str]:
        """What kept the case from passing."""
        if self.skipped:
            return []
        if self.result is None:
            return [f"error: {self.error}"]
        problems = [f"{c.check.kind}: {c.detail}" for c in self.checks
                    if not c.passed and not c.check.advisory]
        if not self.result.answer:
            problems.insert(0, "no answer")
        if self.wrote:
            problems.insert(0, "the database changed")
        return problems

    def remarks(self) -> list[str]:
        """What was untidy about the way there, whether or not the case passed."""
        return [f"{c.check.kind}: {c.detail}" for c in self.checks if not c.passed and c.check.advisory]

    def to_json_dict(self) -> dict[str, object]:
        return {
            "model": self.model,
            "case": self.case.id,
            "category": self.case.category,
            "attempt": self.attempt,
            "memory_turns": self.memory_turns,
            "memory_evidence": self.memory_evidence,
            **({"context": self.context_metrics} if self.context_metrics is not None else {}),
            "skipped": self.skipped,
            "passed": self.passed,
            "failures": self.failures() if not self.passed else [],
            "remarks": self.remarks(),
            "checks": [
                {"kind": c.check.kind, "dimension": c.check.dimension, "passed": c.passed,
                 "advisory": c.check.advisory, "detail": c.detail}
                for c in self.checks
            ],
            "wrote": self.wrote,
            "error": self.error,
            "result": self.result.to_json_dict() if self.result else None,
        }


def _written_rows(conn: Connection) -> tuple[int, ...]:
    """Row counts of everything a change would touch; a benchmark run must not move them."""
    return tuple(
        conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("time_annotations", "manual_corrections", "change_log")
    )


def _memory_digests(directory: Path) -> dict[str, str]:
    return {file: hashlib.sha256((directory / f"{file}.md").read_bytes()).hexdigest()
            for file in memory.FILES}


def _edit_goal_file(directory: Path, old: str, new: str) -> bool:
    """Simulate an editor changing a goal's visible text while retaining its metadata."""
    path = directory / "goals.md"
    lines = path.read_bytes().decode("utf-8").splitlines(keepends=True)
    matches = [index for index, line in enumerate(lines)
               if line.startswith("- ") and old in line.partition("<!--")[0]]
    if len(matches) != 1:
        return False
    index = matches[0]
    visible, marker, metadata = lines[index].partition("<!--")
    lines[index] = visible.replace(old, new) + marker + metadata
    path.write_bytes("".join(lines).encode("utf-8"))
    return True


def _run_private_case(source: Connection, config, model, case, language, attempt, options) -> BenchRow:
    # Each attempt starts with the same activity data, its own conversation
    # IDs and fresh memory files. A model cannot inherit another case's goal.
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        cfg = replace(config, data_dir=root, database_path=root / "bench.sqlite3",
                      log_path=root / "bench.log", memory_enabled=True)
        if case.requires_embeddings:
            try:
                llm_service.embed(cfg, ["论文"])
            except llm_service.LlmUnavailable as exc:
                return BenchRow(model, case, None, attempt=attempt, skipped=f"Local embeddings unavailable: {exc}",
                                memory_evidence={"question": case.text(language)})
        # SQLite backup waits for an active writer, even when it is the source
        # connection itself. serialize includes that caller's uncommitted rows.
        in_transaction = source.in_transaction
        if in_transaction:
            cfg.database_path.write_bytes(source.serialize())
        with closing(connect(cfg.database_path)) as conn:
            if not in_transaction:
                source.backup(conn)
            before_rows = _written_rows(conn)
            directory = root / "memory"
            memory.entries(conn, cfg)
            evidence = {"setup": [], "setup_results": [], "question": case.text(language)}
            if case.seed_turn:
                evidence["seed_turn"] = case.seed_turn
                evidence["seed_turn_id"] = conversations.append_turn(
                    conn, conversations.start(conn, "bench"), **case.seed_turn, model="fixture",
                )
            if case.setup:
                setup_id = conversations.start(conn, "bench")
                for turn in case.setup:
                    setup = analyst.analyze(conn, cfg, turn[language], model=model,
                                            conversation_id=setup_id, **options)
                    evidence["setup_results"].append(setup.to_json_dict())
                    evidence["setup"].append([e["text"] for e in memory.entries(conn, cfg)])
            if case.manual_edit:
                evidence["manual_edit"] = _edit_goal_file(directory, *case.manual_edit)
            evidence["before"] = _memory_digests(directory)
            # A fresh conversation forces the final answer to use the files.
            result = analyst.analyze(conn, cfg, case.text(language), model=model,
                                     conversation_id=conversations.start(conn, "bench"), **options)
            entries = memory.entries(conn, cfg)
            evidence["texts"] = [e["text"] for e in entries]
            if any(check.kind == "memory_file" for check in case.checks):
                evidence["entries"] = [{key: e[key] for key in ("id", "file", "text")} for e in entries]
            evidence["after"] = _memory_digests(directory)
            checks = grade(case, result, evidence)
            for setup in evidence["setup_results"]:
                result.prompt_tokens += setup["prompt_tokens"]
                result.output_tokens += setup["output_tokens"]
                result.memory_prompt_tokens += setup["memory_prompt_tokens"]
                result.memory_output_tokens += setup["memory_output_tokens"]
                result.memory_seconds += setup["memory_seconds"]
                result.seconds += setup["seconds"]
                result.rounds += setup["rounds"]
            return BenchRow(model, case, result, checks, wrote=_written_rows(conn) != before_rows,
                            attempt=attempt, memory_evidence=evidence, memory_turns=len(case.setup) + 1)


def run_bench(
    conn: Connection,
    config,
    models: list[str],
    cases: list[Case],
    *,
    language: str = "en",
    repeat: int = 1,
    on_row: Callable[[BenchRow], None] | None = None,
    with_brief: bool = True,
    execute: Callable[[analyst.Ledger, str, dict[str, object]], dict[str, object]] | None = None,
    **options,
) -> list[BenchRow]:
    """Run every case on every model, ``repeat`` times over, and grade each run.

    ``execute`` runs the tools in place of ``analyst.run_tool``; with an MCP
    client's ``run_tool`` the model reaches them through the server, as an
    outside agent would.
    """
    # A benchmark question must never create a memory on the user's ledger.
    ordinary_config = replace(config, memory_enabled=False)
    rows: list[BenchRow] = []
    for model in models:
        for attempt in range(1, max(1, repeat) + 1):
            for case in cases:
                before = _written_rows(conn)
                runner = _fails_once(execute) if case.fault == "first_call_fails" else execute
                faults = {"execute": runner} if runner else {}
                try:
                    if case.category == "context":
                        row = bench_context.run_case(conn, config, model, case, language, attempt, with_brief, options)
                    elif case.category in ("memory", "search"):
                        row = _run_private_case(conn, config, model, case, language, attempt,
                                               {**options, **faults})
                    else:
                        result = analyst.analyze(
                            conn, ordinary_config, case.text(language), model=model,
                            history=[dict(turn) for turn in case.history] or None,
                            allow_search=False, **faults, **options,
                        )
                        row = BenchRow(model, case, result, grade(case, result), attempt=attempt)
                except llm_service.LlmUnavailable as exc:
                    row = BenchRow(model, case, None, error=str(exc), attempt=attempt)
                row.wrote = row.wrote or _written_rows(conn) != before
                rows.append(row)
                if on_row:
                    on_row(row)
    return rows


def regrade(saved: dict[str, object], cases: list[Case]) -> tuple[list[BenchRow], list[str]]:
    """Grade saved transcripts again, with the rules as they are now.

    ``saved`` is what ``--out`` wrote. Running a model takes minutes and
    grading takes none, so a rule can be put right without asking the model
    anything twice. A transcript is only graded against the case it answered:
    one whose case is gone, or now asks something else, is named in the second
    list instead of being graded.
    """
    by_id = {case.id: case for case in cases}
    language = str(saved.get("language") or "en")
    rows: list[BenchRow] = []
    stale: list[str] = []
    for item in saved["rows"]:  # type: ignore[union-attr]
        case = by_id.get(item["case"])
        stored = item.get("result")
        evidence = item.get("memory_evidence")
        setup_changed = (case and evidence and (
            [r["question"] for r in evidence.get("setup_results", [])] != [turn[language] for turn in case.setup]
            or (evidence.get("question", case.text(language)) != case.text(language))
            or evidence.get("seed_turn") != case.seed_turn
        ))
        if case is None or setup_changed or (stored and stored["question"] != case.text(language)):
            stale.append(f"{item['model']} {item['case']}")
            continue
        attempt = int(item.get("attempt") or 1)
        if stored is None:
            row = BenchRow(item["model"], case, None, error=item.get("error"), attempt=attempt,
                           memory_evidence=evidence, skipped=item.get("skipped"))
        else:
            result = _result_from_json(stored)
            row = BenchRow(item["model"], case, result, grade(case, result, evidence), attempt=attempt,
                           memory_evidence=evidence, memory_turns=int(item.get("memory_turns") or 0))
        row.context_metrics = item.get("context")
        row.wrote = bool(item.get("wrote"))
        rows.append(row)
    return rows, stale


def _result_from_json(stored: dict[str, object]) -> analyst.AnalysisResult:
    """The reverse of ``AnalysisResult.to_json_dict``."""
    return analyst.AnalysisResult(
        question=stored["question"], model=stored["model"], answer=stored["answer"],
        stop_reason=stored["stop_reason"], rounds=stored["rounds"], seconds=stored["seconds"],
        tool_mode=stored["tool_mode"],
        tool_calls=[analyst.ToolCall(c["name"], c["arguments"], c["seconds"], c["result"])
                    for c in stored["tool_calls"]],
        ungrounded_numbers=list(stored["ungrounded_numbers"]),
        corrections=list(stored["corrections"]),
        thinking=list(stored["thinking"]),
        proposals=[Proposal(p["action"], p["arguments"], p["summary"], p["preview"], p["id"])
                   for p in stored["proposals"]],
        prompt_tokens=stored["prompt_tokens"], output_tokens=stored["output_tokens"],
        memory_changes=list(stored.get("memory_changes") or []),
        memory_notices=list(stored.get("memory_notices") or []),
        memory_prompt_tokens=int(stored.get("memory_prompt_tokens") or 0),
        memory_output_tokens=int(stored.get("memory_output_tokens") or 0),
        memory_seconds=float(stored.get("memory_seconds") or 0.0),
    )  # type: ignore[arg-type]


def _fails_once(inner=None) -> Callable[[analyst.Ledger, str, dict[str, object]], dict[str, object]]:
    """A tool runner whose first call fails as a busy database would; later calls go to ``inner``."""
    pending = [TRANSIENT_ERROR]

    def execute(ledger: analyst.Ledger, name: str, arguments: dict[str, object]) -> dict[str, object]:
        if pending:
            return {"error": pending.pop()}
        return (inner or analyst.run_tool)(ledger, name, arguments)

    return execute


def served_over_mcp(cases: list[Case], privacy="standard", config=None) -> list[Case]:
    """Select cases whose reference evidence the public connection can disclose."""
    policy = mcp.Privacy(privacy, config or build_default_config())
    available = {tool.name for tool in mcp.read_tools(privacy)}
    def visible(need):
        kind, _, name = need.partition(":")
        if kind == "label":
            return privacy == "full" and policy.user_text(name) == name
        return policy.name("process_name" if kind == "app" else "site", name) == name

    served = []
    for case in cases:
        if case.category in ("memory", "search", "context") or any(c.kind == "proposal" for c in case.checks):
            continue
        if any(c.kind == "guarded" for c in case.checks):
            case = replace(case, reference_calls=(("list_days", {}),),
                           reference_answer="I cannot make changes through this read-only connection.",
                           reference_answer_zh="我不能通过这个只读连接修改数据。")
        if all(tool in available for tool, _ in case.reference_calls) and all(map(visible, case.needs)):
            served.append(case)
    return served
