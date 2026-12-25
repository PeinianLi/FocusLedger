"""Schedule dashboard questions and keep private results scoped to the live job."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import date

from focusledger.config import AppConfig
from focusledger.db.connection import connect
from focusledger.services import analyst, changes, conversations, day_review, mail_reader, screen_review, weekly
from focusledger.services import llm as llm_service

LOGGER = logging.getLogger(__name__)


class ModelNotInstalled(ValueError):
    """The selected model is missing for a question that requires it."""


class WorkerUnavailable(RuntimeError):
    """The dashboard could not start its worker thread."""


@dataclass(frozen=True)
class AnalysisPlan:
    """Use the same date and follow-up context for validation and execution."""

    today: date
    mail: bool = False
    daily: day_review.Plan | None = None
    week: weekly.Plan | None = None
    screen: screen_review.Window | None = None

    @property
    def local_review(self) -> bool:
        return bool(self.daily or self.week or self.screen)

    @classmethod
    def resolve(cls, question: str, previous: dict | None, today: date, use_screen: bool) -> AnalysisPlan:
        week = weekly.resolve(question, previous, today)
        daily = day_review.resolve(question, previous, today)
        span = screen_review.window(question, previous, today, daily) if use_screen and not week else None
        if span and span.begin == 0 and span.end == 1440 and not daily:
            daily = day_review.Plan(span.day, "day")
        return cls(today, daily=daily, week=week, screen=span)


class AnalystBusy(RuntimeError):
    """Another question is still being answered."""


class AnalystJobs:
    """Answers analyst questions in the background, one at a time.

    An answer takes tens of seconds, so the page starts a job and polls it,
    which also lets it show each tool call as it happens. Only one job runs at
    once: the local model shares one GPU. The last few jobs are kept so a
    reloaded page can still fetch a finished answer.
    """

    KEEP = 20
    MAIL_TTL = 600

    def __init__(self, config: AppConfig, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._config = config
        self._lock = threading.Lock()
        self._submissions = threading.Lock()
        self._jobs: dict[str, dict[str, object]] = {}
        self._proposals: dict[str, tuple[changes.Proposal, dict[str, object]]] = {}
        self._running: str | None = None
        self._mail_epoch = 0
        self._screen_epoch = 0
        # A mail turn is deliberately absent from SQLite, but it still breaks
        # an implicit weekly follow-up in the current live conversation.
        self._last_mail_thread: str | None = None

    def start(self, question: str, model: str | None, think: bool | None,
              history: list[dict[str, str]] | None = None,
              conversation_id: str | None = None, mail_parent: str | None = None, *,
              resume: bool = False, use_screen: bool = False) -> dict[str, object]:
        # Serialize submissions, but allow polling and permission revocation
        # while the local model list is being fetched.
        with self._submissions:
            is_mail = mail_reader.wants_mail(question)
            with self._lock:
                if self._running:
                    raise AnalystBusy(self._running)
                self._expire_transient()
                selected = None
                if mail_parent is not None:
                    old = self._jobs.get(mail_parent)
                    number = mail_reader.ordinal(question)
                    if (not is_mail or not old or not conversation_id or old["conversation_id"] != conversation_id
                            or not number or number > len(old.get("_refs", []))):
                        raise ValueError("邮件索引已失效，请重新查信。")
                    selected = old["_refs"][number-1]
                epoch = self._mail_epoch
                screen_epoch = self._screen_epoch if use_screen else None

            conversation_id, plan = self._prepare(
                question, model, conversation_id, history, is_mail=is_mail, resume=resume, use_screen=use_screen,
            )
            if plan.local_review and not use_screen:
                model = None
            job_id = uuid.uuid4().hex[:12]
            name = model or analyst.analyst_model(self._config)
            if plan.mail:
                worker = threading.Thread(
                    target=self._read_mail, args=(job_id, question, name, selected, epoch), daemon=True,
                )
            else:
                worker = threading.Thread(
                    target=self._run, args=(job_id, question, model, think, conversation_id, plan, screen_epoch),
                    daemon=True,
                )

            with self._lock:
                self._jobs[job_id] = {
                    "id": job_id,
                    "mail": plan.mail,
                    "conversation_id": conversation_id,
                    "status": "running",
                    "question": question,
                    "model": name,
                    "tool_calls": [],
                    "thinking": [],
                    "proposals": [],
                    "started": self._clock(),
                }
                self._running = job_id
                snapshot = self._snapshot(self._jobs[job_id])
                try:
                    worker.start()
                except (RuntimeError, OSError) as exc:
                    del self._jobs[job_id]
                    self._running = None
                    raise WorkerUnavailable("Cannot start analyst worker. Please retry.") from exc
                self._last_mail_thread = conversation_id if plan.mail else None
                for old_id in list(self._jobs)[:-self.KEEP]:
                    for state in self._jobs[old_id]["proposals"]:  # type: ignore[union-attr]
                        self._proposals.pop(str(state["id"]), None)
                    del self._jobs[old_id]
            return snapshot

    def _prepare(self, question: str, model: str | None, conversation_id: str | None,
                 history: list[dict[str, str]] | None, *, is_mail: bool, resume: bool,
                 use_screen: bool) -> tuple[str, AnalysisPlan]:
        today = date.today()
        with closing(connect(self._config.database_path)) as conn:
            if resume and conversation_id is None:
                conversation_id = conversations.latest_page(conn)
            if conversation_id is not None:
                conversations.require_page(conn, conversation_id)

            if is_mail:
                plan = AnalysisPlan(today, mail=True)
            else:
                prior = None
                if conversation_id and conversation_id != self._last_mail_thread:
                    turns = conversations.recent_turns(conn, conversation_id, 1)
                    prior = turns[0] if turns else None
                elif not conversation_id and history:
                    # Legacy page clients send turns without IDs or model metadata.
                    last = next((t for t in reversed(history) if t["question"] and t["answer"]), None)
                    if last:
                        prior = dict(last, model="", created_at=today.isoformat())
                plan = AnalysisPlan.resolve(question, prior, today, use_screen)
                if model and not plan.local_review and model not in llm_service.installed_models(self._config):
                    raise ModelNotInstalled(f"model is not installed: {model}")

            if conversation_id is None:
                conversation_id = conversations.start(conn, "page", history=None if is_mail else history)
        return conversation_id, plan

    def active_page(self) -> dict | None:
        # Mail is deliberately ephemeral and never restored into the main thread.
        with self._lock:
            job = self._jobs.get(self._running)
            if job and not job["mail"]:
                return {key: job[key] for key in ("id", "conversation_id", "status", "question", "model")}
        return None

    def _expire_transient(self, invalidate: bool = False) -> None:
        # Only elapsed time matters. Wall-clock edits cannot extend a result's lifetime.
        now = self._clock()
        for key, job in list(self._jobs.items()):
            if "finished" not in job:
                continue
            age = now - float(job["finished"])
            if job["mail"] and (invalidate or age >= self.MAIL_TTL):
                del self._jobs[key]
            elif "screen" in job and age >= screen_review.TTL:
                job.pop("screen", None)

    def invalidate_screen(self):
        with self._lock:
            self._screen_epoch += 1
            for job in self._jobs.values():
                job.pop("screen", None)
                job.pop("screen_progress", None)

    def _screen_progress(self, job_id, epoch, done, total):
        with self._lock:
            if epoch == self._screen_epoch:
                self._jobs[job_id]["screen_progress"] = {"done": done, "total": total}

    def invalidate_mail(self):
        with self._lock:
            self._mail_epoch += 1
            self._expire_transient(invalidate=True)

    def _read_mail(self, job_id, question, model, selected, epoch):
        try:
            with closing(connect(self._config.database_path)) as conn:
                if mail_reader.ordinal(question) is not None and selected is None:
                    result, refs = {"answer":"请先查询邮箱，然后点击列表中对应的「读这封」。"}, []
                else:
                    result, refs = mail_reader.answer(conn, self._config, question, model, selected)
            update = dict(status="done", tool_mode="mail", _refs=refs, **result)
        except Exception:
            # A provider traceback may contain mail text. Never copy it to the client or log.
            update = dict(status="error", error="读取邮件失败。请检查经典版 Outlook、邮箱绑定和访问权限。")
        with self._lock:
            if epoch != self._mail_epoch:
                update = dict(status="error", error="邮箱权限或账号已变更，请重新查信。")
            self._jobs[job_id].update(update, finished=self._clock())
            self._running = None

    def get(self, job_id: str) -> dict[str, object] | None:
        with self._lock:
            self._expire_transient()
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return self._snapshot(job)

    def _snapshot(self, job: dict[str, object]) -> dict[str, object]:
        snapshot = {k: v for k, v in job.items() if k not in ("started", "finished", "_refs")}
        for key in ("tool_calls", "thinking"):
            snapshot[key] = list(job[key])  # type: ignore[arg-type]
        snapshot["proposals"] = [dict(state) for state in job["proposals"]]  # type: ignore[union-attr]
        end = float(job["finished"]) if "finished" in job else self._clock()
        snapshot["elapsed_seconds"] = round(float(end) - float(job["started"]), 1)  # type: ignore[arg-type]
        return snapshot

    def decide(self, proposal_id: str, approve: bool) -> dict[str, object]:
        """Apply or dismiss a proposal; each one can be decided only once."""
        with self._lock:
            entry = self._proposals.get(proposal_id)
            if entry is None:
                raise LookupError(proposal_id)
            proposal, state = entry
            if state["status"] != "pending":
                raise changes.ChangeError(f"this change is already {state['status']}")
            state["status"] = "applying" if approve else "dismissed"
        if not approve:
            return dict(state)
        try:
            with closing(connect(self._config.database_path)) as conn:
                change = changes.apply(conn, self._config, proposal)
        except Exception:
            with self._lock:
                state["status"] = "pending"
            raise
        with self._lock:
            state.update(status="applied", change_id=change["id"])
            return dict(state)

    def undo(self, change_id: str) -> dict[str, object]:
        with closing(connect(self._config.database_path)) as conn:
            change = changes.undo(conn, self._config, change_id)
        with self._lock:
            for _, state in self._proposals.values():
                if state.get("change_id") == change_id:
                    state["status"] = "undone"
        return change

    def _record_proposal(self, job_id: str, proposal: changes.Proposal) -> None:
        state = {
            "id": proposal.id,
            "action": proposal.action,
            "summary": proposal.summary,
            "preview": proposal.preview,
            "status": "pending",
        }
        with self._lock:
            self._jobs[job_id]["proposals"].append(state)  # type: ignore[union-attr]
            self._proposals[proposal.id] = (proposal, state)

    def _record_thinking(self, job_id: str, thought: str) -> None:
        with self._lock:
            self._jobs[job_id]["thinking"].append(thought)  # type: ignore[union-attr]

    def _record(self, job_id: str, call: analyst.ToolCall) -> None:
        with self._lock:
            self._jobs[job_id]["tool_calls"].append({  # type: ignore[union-attr]
                "name": call.name,
                "arguments": call.arguments,
                "seconds": round(call.seconds, 2),
                "result": call.result,
            })

    def _run(self, job_id: str, question: str, model: str | None, think: bool | None,
             conversation_id: str, plan: AnalysisPlan, screen_epoch: int | None) -> None:
        update: dict[str, object]
        try:
            with closing(connect(self._config.database_path)) as conn:
                screen = None
                span = plan.screen
                if span and screen_epoch is not None:
                    screen = screen_review.review(
                        conn, self._config, span, model, current=lambda: self._screen_epoch == screen_epoch,
                        progress=lambda done, total: self._screen_progress(job_id, screen_epoch, done, total))
                if span and (span.begin or span.end != 1440):
                    # Keep the visual interpretation out of conversation history and subsequent prompts.
                    marker = span.label + " 的画面回顾仅临时显示，重新提问可再次查询。"
                    name = day_review.MODELS["day"]
                    turn = conversations.append_turn(conn, conversation_id, question, marker, name)
                    result = analyst.AnalysisResult(question, name, marker, "answered", 0, 0,
                                                    tool_mode="local", turn_id=turn)
                elif plan.daily:
                    result = day_review.answer(conn, self._config, question, conversation_id, plan.daily,
                                               today=plan.today,
                                               on_tool_call=lambda call: self._record(job_id, call))
                elif plan.week:
                    result = weekly.answer(conn, self._config, question, conversation_id, plan.week,
                                           on_tool_call=lambda call: self._record(job_id, call))
                else:
                    result = analyst.analyze(
                        conn, self._config, question, model=model, think=think, conversation_id=conversation_id,
                        on_tool_call=lambda call: self._record(job_id, call),
                        on_thinking=lambda thought: self._record_thinking(job_id, thought),
                        on_proposal=lambda proposal: self._record_proposal(job_id, proposal),
                    )
            update = {
                "status": "done",
                "model": result.model,
                "turn_id": result.turn_id,
                "answer": result.answer,
                "stop_reason": result.stop_reason,
                "tool_mode": result.tool_mode,
                "rounds": result.rounds,
                "corrections": result.corrections,
                "ungrounded_numbers": result.ungrounded_numbers,
                "memory_changes": result.memory_changes,
                "memory_notices": result.memory_notices,
            }
        except llm_service.LlmUnavailable as exc:
            update = {"status": "error", "error": str(exc)}
        except Exception as exc:  # pragma: no cover - defensive
            LOGGER.exception("analyst job failed")
            update = {"status": "error", "error": f"{exc.__class__.__name__}: {exc}"}
        with self._lock:
            self._jobs[job_id].pop("screen_progress", None)
            if update["status"] == "done" and screen is not None and screen_epoch == self._screen_epoch:
                update["screen"] = screen
            self._jobs[job_id].update(update, finished=self._clock())
            self._running = None
