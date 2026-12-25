"""Loopback-only HTTP server that serves the live report UI.

The server holds no derived state: every ``/api/report`` request re-reads the
raw events out of SQLite and re-derives the timelines, so a browser tab left
open keeps showing current data while the agent is running.

It binds to the loopback interface only. This data is a personal attention
record and must never be reachable from the network.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from contextlib import closing
from datetime import date, datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from focusledger.agent.heartbeat import heartbeat_stale_after, latest_heartbeat
from focusledger.config import AppConfig
from focusledger.services.context import local_brief
from focusledger.db.connection import connect
from focusledger.server.analyst_jobs import AnalystBusy, AnalystJobs, ModelNotInstalled, WorkerUnavailable
from focusledger.services import analyst, changes, conversations, dictation, memory, sensors
from focusledger.services import llm as llm_service
from focusledger.services.attention import AttentionPolicy
from focusledger.services.report import build_report_data
from focusledger.services.retention import pending_archive_dates
from focusledger.services.storage import storage_summary

LOGGER = logging.getLogger(__name__)

STATIC_ROOT = Path(__file__).resolve().parent / "static"
MAX_BODY_BYTES = 64 * 1024
MAX_QUESTION_CHARS = 1000
MAX_ANSWER_CHARS = 6000
MODEL_NAME = re.compile(r"^[A-Za-z0-9][\w.:/-]{0,99}$")

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


class ReportServer(ThreadingHTTPServer):
    """HTTP server carrying the app config for its handlers."""

    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second process bind a port another one
    # is already listening on, and requests then reach either of them.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, address: tuple[str, int], config: AppConfig, initial_day: date):
        self.config = config
        self.initial_day = initial_day
        self.policy = AttentionPolicy.from_config(config)
        self.analyst_jobs = AnalystJobs(config)
        self.dictation = dictation.Dictation(config.data_dir)
        self.sensors = sensors.Registry(config, _agent_status)
        super().__init__(address, ReportRequestHandler)

    @property
    def url(self) -> str:
        host, port = self.server_address[0], self.server_address[1]
        return f"http://{host}:{port}/"


class ReportRequestHandler(BaseHTTPRequestHandler):
    server_version = "FocusLedger"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # --- routing -------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        parsed = urlparse(self.path)
        route = parsed.path
        try:
            if route.startswith("/api/") and not self._host_allowed():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "unexpected Host header"})
            elif route == "/":
                self._serve_static("index.html")
            elif route in ("/api/sensors", "/api/overview") or route.startswith("/api/sensors/"):
                self._sensor_request(route, parse_qs(parsed.query, keep_blank_values=True))
            elif route == "/api/report":
                self._serve_report(parse_qs(parsed.query))
            elif route == "/api/brief":
                brief, text = local_brief(self.server.config)
                self._send_json(HTTPStatus.OK, {"privacy": brief["privacy"], "text": text})
            elif route == "/api/status":
                self._serve_status()
            elif route == "/api/days":
                self._serve_days()
            elif route == "/api/storage":
                self._serve_storage()
            elif route == "/api/analyst/conversation":
                self._serve_page_conversation(parse_qs(parsed.query))
            elif route == "/api/analyst/models":
                self._serve_analyst_models()
            elif route in ("/api/memory", "/api/memory/log"):
                self._memory("list" if route == "/api/memory" else "log")
            elif route == "/api/changes":
                self._serve_changes()
            elif route.startswith("/api/analyst/jobs/"):
                self._serve_analyst_job(route[len("/api/analyst/jobs/"):])
            elif route.startswith("/static/"):
                self._serve_static(route[len("/static/"):])
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        except BrokenPipeError:
            # The browser navigated away mid-response; nothing to recover.
            pass
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        route = urlparse(self.path).path
        try:
            if not self._host_allowed():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "unexpected Host header"})
            elif not self._origin_allowed(required=(
                route == "/api/analyst/dictation" or route.startswith("/api/sensors/screenshots/")
            )):
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "unexpected origin"})
            elif route.startswith("/api/sensors/"):
                self._sensor_request(route, {})
            elif route == "/api/memory":
                self._memory("save")
            elif re.fullmatch(r"/api/memory/log/[^/]+/undo", route):
                self._memory("undo", route.split("/")[4])
            elif route == "/api/analyst/dictation":
                self._dictate()
            elif route == "/api/analyst/ask":
                self._start_analyst_job()
            elif route.startswith("/api/analyst/proposals/"):
                self._decide_proposal(route[len("/api/analyst/proposals/"):])
            elif route.startswith("/api/changes/") and route.endswith("/undo"):
                self._undo_change(route[len("/api/changes/"):-len("/undo")])
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_DELETE(self) -> None:  # noqa: N802 - stdlib naming
        route = urlparse(self.path).path
        try:
            if not self._host_allowed():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "unexpected Host header"})
            elif not self._origin_allowed():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "unexpected origin"})
            elif re.fullmatch(r"/api/memory/[^/]+", route):
                self._memory("delete", route.rsplit("/", 1)[1])
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover - defensive
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def _host_allowed(self) -> bool:
        """Only answer API calls addressed to this loopback server.

        A web page can point its own domain at 127.0.0.1 (DNS rebinding) and
        then read responses as same-origin. Its requests still carry that
        domain in Host, so checking Host keeps the API private to pages that
        were really loaded from this address.
        """
        port = self.server.server_address[1]
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1:
            return False
        host = hosts[0].strip().lower()
        return host in {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

    def _origin_allowed(self, *, required: bool = False) -> bool:
        """Validate writes after _host_allowed has checked the loopback host and port."""
        origins = self.headers.get_all("Origin", [])
        sites = self.headers.get_all("Sec-Fetch-Site", [])
        if len(origins) > 1 or sites not in ([], ["same-origin"]):
            return False
        if not origins:
            # Existing non-browser clients of the JSON endpoints do not send Origin.
            return not required and not sites
        origin = origins[0].strip().lower()
        expected = "http://" + self.headers["Host"].strip().lower()
        if origin == expected:
            return True
        # Some browser configurations strip the port. Only accept the *same* loopback
        # hostname when the browser itself attests to matching scheme, host AND port.
        # An explicit different port, "null", and merely "same-site" all stay blocked.
        return sites == ["same-origin"] and origin == expected.rsplit(":", 1)[0]

    # --- handlers ------------------------------------------------------
    def _sensor_request(self, route: str, query: dict[str, list[str]]) -> None:
        registry = self.server.sensors
        try:
            if self.command == "POST":
                match = re.fullmatch(r"/api/sensors/([a-z0-9_]+)/([a-z_]+)", route)
                if not match:
                    raise LookupError
                body = self._read_json_body()
                if body is None:
                    return
                payload = registry.command(*match.groups(), body)
                if match[1] == "mail" and match[2] in ("permission", "forget"):
                    self.server.analyst_jobs.invalidate_mail()
                if match[1] == "screenshots" and match[2] in ("permission", "clear", "disable", "configure"):
                    self.server.analyst_jobs.invalidate_screen()
            elif route in ("/api/sensors", "/api/overview"):
                payload = registry.catalog(overview=route == "/api/overview")
            elif match := re.fullmatch(r"/api/sensors/([a-z0-9_]+)", route):
                sensors.validate(not set(query) - {"days"} and len(query.get("days", ["7"])) == 1)
                payload = registry.detail(match[1], query.get("days", ["7"])[0])
            else:
                raise LookupError
        except sensors.Invalid as error:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except sensors.Busy:
            self._send_json(HTTPStatus.CONFLICT, {"error": "该感知器正在处理请求，请稍后重试。"})
        except PermissionError:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "请先检查感知器的看板权限。"})
        except LookupError:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "未知的感知器或操作。"})
        except ValueError as error:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
        except Exception:
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "无法访问本地数据，请检查数据目录或 Outlook 状态。"})
        else:
            self._send_json(HTTPStatus.OK, payload)

    def _serve_report(self, query: dict[str, list[str]]) -> None:
        raw_date = (query.get("date") or ["today"])[0]
        try:
            day = _resolve_day(raw_date)
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid date"})
            return

        config = self.server.config  # type: ignore[attr-defined]
        with closing(connect(config.database_path)) as conn:
            payload = build_report_data(
                conn,
                day,
                config.poll_interval_seconds,
                self.server.policy,  # type: ignore[attr-defined]
                config,
            )
            payload["agent"] = _agent_status(conn, config)
        payload["meta"]["live"] = raw_date == "today"  # type: ignore[index]
        self._send_json(HTTPStatus.OK, payload)

    def _serve_status(self) -> None:
        config = self.server.config  # type: ignore[attr-defined]
        with closing(connect(config.database_path)) as conn:
            self._send_json(HTTPStatus.OK, _agent_status(conn, config))

    def _serve_days(self) -> None:
        config = self.server.config  # type: ignore[attr-defined]
        with closing(connect(config.database_path)) as conn:
            dates = analyst.tracked_dates(conn)
        self._send_json(HTTPStatus.OK, {
            "dates": dates,
            "today": date.today().isoformat(),
            "initial": self.server.initial_day.isoformat(),  # type: ignore[attr-defined]
        })

    def _serve_storage(self) -> None:
        config = self.server.config  # type: ignore[attr-defined]
        with closing(connect(config.database_path)) as conn:
            self._send_json(HTTPStatus.OK, storage_summary(conn, config))

    def _serve_page_conversation(self, query: dict[str, list[str]]) -> None:
        config = self.server.config  # type: ignore[attr-defined]
        selected = (query.get("id") or [None])[0]
        try:
            with closing(connect(config.database_path)) as conn:
                before = (query.get("before") or [None])[0]
                active = self.server.analyst_jobs.active_page() if not before and not selected else None
                if active:
                    selected = active["conversation_id"]
                payload = conversations.page_history(conn, selected, before=before)
                if active:
                    payload["active"] = active
        except ValueError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, payload)

    def _serve_analyst_models(self) -> None:
        config = self.server.config  # type: ignore[attr-defined]
        payload: dict[str, object] = {
            "default": analyst.analyst_model(config),
            "enabled": bool(config.llm_enabled),
        }
        try:
            payload["models"] = list(llm_service.installed_models(config))
            payload["available"] = bool(config.llm_enabled)
        except llm_service.LlmUnavailable as exc:
            payload.update(models=[], available=False, detail=str(exc))
        if not config.llm_enabled:
            payload["detail"] = "llm_enabled is false in config"
        self._send_json(HTTPStatus.OK, payload)

    def _serve_analyst_job(self, job_id: str) -> None:
        job = self.server.analyst_jobs.get(job_id)  # type: ignore[attr-defined]
        if job is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "no such job"})
        else:
            self._send_json(HTTPStatus.OK, job)

    def _memory(self, action: str, target: str | None = None) -> None:
        config = self.server.config  # type: ignore[attr-defined]
        if action == "list":
            payload = {"enabled": config.memory_enabled, "path": str(config.data_dir / "memory"),
                       "files": memory.FILES, "entries": []}
            if config.memory_enabled:
                with closing(connect(config.database_path)) as conn:
                    payload["entries"] = memory.entries(conn, config)
            self._send_json(HTTPStatus.OK, payload)
            return
        if not config.memory_enabled:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Memory is disabled in config."})
            return
        body = {}
        if action in ("undo", "save") or (action == "delete" and self.headers.get("Content-Length") not in (None, "0")):
            body = self._read_json_body()
            if body is None:
                return
        expected = body.get("expected")
        if expected is not None and not (isinstance(expected, dict)
                and all(isinstance(expected.get(k), str) for k in ("id", "file", "text"))):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid original memory entry."})
            return
        try:
            with closing(connect(config.database_path)) as conn:
                if action == "log":
                    result = {"changes": memory.log(conn, config)}
                elif action == "undo":
                    result = memory.undo(conn, config, target)
                else:
                    if action == "delete":
                        op = {"op": "delete", "id": target}
                    elif "id" in body:
                        op = {"op": "update", "id": body["id"], "text": body.get("text")}
                    else:
                        op = {"op": "add", "file": body.get("file", "notes"), "text": body.get("text")}
                    if expected is not None and expected["id"] != op.get("id"):
                        raise ValueError("Original entry ID does not match the selected entry.")
                    result = memory.apply(conn, config, op, expected=expected)
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, result)

    def _serve_changes(self) -> None:
        config = self.server.config  # type: ignore[attr-defined]
        with closing(connect(config.database_path)) as conn:
            self._send_json(HTTPStatus.OK, {"changes": changes.list_changes(conn)})

    def _read_json_body(self) -> dict[str, object] | None:
        """The JSON object in the request, or None after sending the error."""
        content_type = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if content_type != "application/json":
            # A plain form post from another site cannot set this type
            # without a CORS preflight, which this server never grants.
            self._send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "send JSON"})
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "request too large"})
            return None
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid JSON"})
            return None
        return body

    def _decide_proposal(self, proposal_id: str) -> None:
        body = self._read_json_body()
        if body is None:
            return
        decision = body.get("decision")
        if decision not in ("approve", "dismiss"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "decision must be approve or dismiss"})
            return
        try:
            state = self.server.analyst_jobs.decide(  # type: ignore[attr-defined]
                proposal_id, approve=decision == "approve"
            )
        except LookupError:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "no such proposal"})
            return
        except changes.ChangeError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, state)

    def _undo_change(self, change_id: str) -> None:
        if self._read_json_body() is None:
            return
        try:
            change = self.server.analyst_jobs.undo(change_id)  # type: ignore[attr-defined]
        except changes.ChangeError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            return
        self._send_json(HTTPStatus.OK, change)

    def _dictate(self) -> None:
        """Accept small 16 kHz mono PCM chunks only from the live dashboard."""
        action = self.headers.get("X-Dictation-Action", "")
        token = self.headers.get("X-Dictation-Token", "")
        if self.headers.get("Content-Type") != "application/octet-stream" or "Transfer-Encoding" in self.headers:
            self._send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "expected PCM"})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 <= length <= dictation.MAX_CHUNK:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "invalid chunk size"})
            return
        if (action not in {"start", "audio", "finish", "cancel"} or length % 2
                or (action in {"start", "cancel"} and length) or (action == "audio" and not length)
                or (action != "start" and not re.fullmatch("[0-9a-f]{32}", token))):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid dictation request"})
            return
        data = self.rfile.read(length)
        if len(data) != length:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "incomplete audio"})
            return
        try:
            result = self.server.dictation.handle(action, token, data)
        except dictation.DictationError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except Exception:
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "本地语音识别不可用，请重新启动看板。"})
        else:
            self._send_json(HTTPStatus.OK, result)

    def _start_analyst_job(self) -> None:
        body = self._read_json_body()
        if body is None:
            return

        question = str(body.get("question") or "").strip() if isinstance(body, dict) else ""
        model = body.get("model")
        think = body.get("think")
        conversation_id = body.get("conversation_id")
        parent = body.get("mail_parent")
        if parent is not None and (not isinstance(parent, str) or not re.fullmatch("[0-9a-f]{12}",parent)):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid mail reference"})
            return
        if conversation_id is not None and not (
            isinstance(conversation_id, str) and re.fullmatch(r"c_[0-9a-f]{12}", conversation_id)
        ):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid conversation ID"})
            return
        history = body.get("history") or []
        valid_history = isinstance(history, list) and len(history) <= analyst.MAX_HISTORY_TURNS and all(
            isinstance(turn, dict)
            and isinstance(turn.get("question"), str) and len(turn["question"]) <= MAX_QUESTION_CHARS
            and isinstance(turn.get("answer"), str) and len(turn["answer"]) <= MAX_ANSWER_CHARS
            for turn in history
        )
        if not valid_history:
            self._send_json(HTTPStatus.BAD_REQUEST, {
                "error": f"history must be up to {analyst.MAX_HISTORY_TURNS} "
                         "{question, answer} turns",
            })
            return
        if not question or len(question) > MAX_QUESTION_CHARS:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"error": f"question must be 1-{MAX_QUESTION_CHARS} characters"},
            )
            return
        if model is not None and not (isinstance(model, str) and MODEL_NAME.match(model)):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid model name"})
            return
        if think is not None and not isinstance(think, bool):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "think must be true, false or null"})
            return
        use_screen = body.get("screen_review", False)
        if type(use_screen) is not bool or (use_screen and not self._origin_allowed(required=True)):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Screen review requires a same-origin dashboard request."})
            return
        resume = body.get("resume", False)
        if type(resume) is not bool:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "invalid resume flag"})
            return
        try:
            job = self.server.analyst_jobs.start(  # type: ignore[attr-defined]
                question, model, think,
                [{"question": t["question"], "answer": t["answer"]} for t in history],
                conversation_id, parent, resume=resume, use_screen=use_screen,
            )
        except (llm_service.LlmUnavailable, WorkerUnavailable) as exc:
            self._send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": str(exc)})
            return
        except ModelNotInstalled as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return
        except ValueError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"{exc}. Start a new conversation."})
            return
        except AnalystBusy as busy:
            self._send_json(
                HTTPStatus.CONFLICT,
                {"error": "another question is still being answered", "job": str(busy)},
            )
            return
        self._send_json(HTTPStatus.ACCEPTED, job)

    def _serve_static(self, relative: str) -> None:
        target = (STATIC_ROOT / relative).resolve()
        # Path traversal guard: the resolved file must stay under STATIC_ROOT.
        if not target.is_file() or STATIC_ROOT not in target.parents:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        body = target.read_bytes()
        content_type = CONTENT_TYPES.get(target.suffix, "application/octet-stream")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        # The UI is regenerated per request; never let a browser cache it.
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def _send_json(self, status: HTTPStatus, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = True

    def log_message(self, fmt: str, *args) -> None:
        """Silence per-request logging; the CLI prints its own summary."""
        return


def _resolve_day(raw: str) -> date:
    """Resolve a date parameter, keeping ``today`` live across midnight."""
    if raw == "today":
        return date.today()
    return date.fromisoformat(raw)


def _agent_status(conn, config: AppConfig) -> dict[str, object]:
    heartbeat = latest_heartbeat(conn)
    pending = len(pending_archive_dates(conn, config.raw_retention_days))
    if not heartbeat:
        return {"status": "unknown", "stale": True, "age_seconds": None,
                "pending_archive_days": pending}
    timestamp = str(heartbeat["timestamp"])
    try:
        moment = datetime.fromisoformat(timestamp)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - moment).total_seconds()
    except ValueError:
        age = None
    stale_after = heartbeat_stale_after(config.poll_interval_seconds)
    return {
        "status": str(heartbeat["status"]),
        "timestamp": timestamp,
        "age_seconds": age,
        "stale": bool(heartbeat["status"] not in ("running", "paused") or (age is not None and age > stale_after)),
        "pid": heartbeat.get("pid"),
        "poll_interval_seconds": config.poll_interval_seconds,
        "pending_archive_days": pending,
    }


def create_server(config: AppConfig, day: date, host: str = "127.0.0.1", port: int = 0) -> ReportServer:
    """Bind a report server. ``port=0`` lets the OS pick a free port."""
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("report server only binds to the loopback interface")
    return ReportServer((host, port), config, day)


def serve_forever(server: ReportServer) -> None:
    # Serve on the main thread: its select loop wakes every half second, which
    # is when Ctrl+C gets through. A thread.join() here never wakes for it on
    # Windows, so the server could not be stopped.
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
