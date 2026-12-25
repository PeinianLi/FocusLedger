"""Local dashboard sensors. Opening a page may query local summaries, never an external provider."""
from __future__ import annotations

import os
import re
import sqlite3
import threading
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone

from focusledger.agent import control
from focusledger.db.connection import connect
from focusledger.services import mail_sensor, outlook_bridge, proactive, screenshots, settings
from focusledger.services.activity import day_segments, summarize_attention_segments, summarize_segments_by_app
from focusledger.services.attention import AttentionPolicy


class Invalid(ValueError):
    """Request validation failed before any provider call."""


class Busy(RuntimeError):
    pass


def validate(condition):
    if not condition:
        raise Invalid("请求参数无效，请刷新后重试。")


@contextmanager
def outlook_thread():
    # ThreadingHTTPServer dispatches outside the main COM apartment.
    if os.name != "nt":
        raise ValueError("需要 Windows 经典版 Outlook。")
    import pythoncom
    pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


class Sensor:
    """Opt in to each operation explicitly. An absent capability is always denied."""
    key: str
    title: str
    description: str
    permissions: dict[str, bool] = {}
    actions: dict[str, str | None] = {}

    def __init__(self, config):
        self.config = config

    def status(self, db):
        return {"state": "ready"}

    def summary(self, db):
        return {}

    def detail(self, db, days):
        raise PermissionError

    def execute(self, db, action, body):
        raise PermissionError


class Activity(Sensor):
    key = "activity"
    title = "桌面活动"
    description = "前台应用、窗口和键鼠空闲时长"
    permissions = {"overview": True, "control": True, "suggestions": True}
    actions = {"pause": "control", "resume": "control"}

    def __init__(self, config, agent_status):
        super().__init__(config)
        self.agent_status = agent_status

    def status(self, db):
        agent = self.agent_status(db, self.config)
        until = control.paused_until(db)
        state = "offline" if agent["stale"] else agent["status"]
        if until and state != "offline":
            state = "paused"
        return {"state": state, "pause_until": until, "heartbeat": agent.get("timestamp"),
                "interval": self.config.poll_interval_seconds}

    def summary(self, db):
        apps, attention = day_segments(db, date.today(), AttentionPolicy.from_config(self.config))
        stats = summarize_attention_segments(apps, attention)
        hours = [{"focus": 0, "tracked": 0} for _ in range(24)]
        for segment in attention:
            moment = datetime.fromisoformat(str(segment["started_at"]))
            start = moment.hour * 3600 + moment.minute * 60 + moment.second
            end = min(86400, start + float(segment["duration_seconds"] or 0))
            while start < end:
                i = int(start // 3600)
                limit = min((i+1) * 3600, end)
                hours[i]["tracked"] += limit - start
                hours[i]["focus"] += (limit - start) * float(segment["attention_weight"] or 0)
                start = limit
        ranked = summarize_segments_by_app(apps)
        return {"hours": hours, "focus": stats.get("effective_seconds", 0),
                "tracked": stats.get("raw_seconds", 0), "app_count": len(ranked),
                "apps": [{"name": str(r["process_name"]), "seconds": r["total_seconds"]}
                         for r in ranked[:5]]}

    def execute(self, db, action, body):
        if action == "pause":
            validate(set(body) == {"duration"} and body["duration"] in ("15", "60", "tomorrow", "forever"))
            return {"pause_until": control.pause(db, body["duration"])}
        validate(action == "resume" and not body)
        control.resume(db)
        return {"pause_until": None}


class Mail(Sensor):
    key = "mail"
    title = "电子邮件"
    description = "多账号收发节奏与同步状态"
    permissions = {"overview": True, "history": True, "suggestions": True, "outlook": False, "analyst": False}
    actions = {"discover": "outlook", "link": "outlook", "sync": "outlook", "forget": "history"}

    @property
    def path(self):
        return self.config.data_dir / "mail" / "metadata.sqlite3"

    def status(self, db):
        if not self.path.is_file():
            return {"state": "empty"}
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            count = conn.execute("SELECT count(*) FROM account_keys").fetchone()[0]
            issues = 0
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='mail_scans'").fetchone():
                issues = conn.execute("SELECT count(*) FROM mail_scans WHERE state != 'read'").fetchone()[0]
            return {"state": "partial" if issues else "ready" if count else "empty"}

    def summary(self, db):
        return mail_sensor.dashboard(self.path, 1, totals_only=True)

    def detail(self, db, days):
        return mail_sensor.dashboard(self.path, days)

    def execute(self, db, action, body):
        alias = body.get("alias")
        if alias is not None:
            validate(isinstance(alias, str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,47}", alias))
        if action == "forget":
            validate(alias and set(body) == {"alias", "confirm"} and body["confirm"] == alias)
            return {"removed": mail_sensor.forget(self.path, alias)}
        if action == "discover":
            validate(not body)
        elif action == "link":
            validate(alias and set(body) == {"alias", "code"} and isinstance(body["code"], str)
                     and re.fullmatch("[a-f0-9]{16}", body["code"]))
        elif action == "sync":
            validate(set(body) in ({"days"}, {"alias", "days"}) and type(body["days"]) is int
                     and body["days"] in (7, 14, 28, 90) and ("alias" not in body or alias))
        else:
            raise PermissionError
        with outlook_thread():
            if action == "discover":
                result = outlook_bridge.available()
                if self.path.is_file():
                    with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
                        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='outlook_links'").fetchone():
                            linked = dict(conn.execute("SELECT substr(store_key,1,16),account FROM outlook_links"))
                            for row in result["stores"]:
                                row["alias"] = linked.get(row["code"])
                return result
            if action == "link":
                return outlook_bridge.link(self.path, alias, body["code"])
            return outlook_bridge.sync(self.path, body["days"], alias)


class Screenshots(Sensor):
    key = "screenshots"
    title = "屏幕截图"
    description = "Windows · 分屏采样，按画面变化保存，可单独授权本机 AI 回顾"
    permissions = {"screen_review": False}
    actions = {"configure": None, "disable": None, "clear": None}

    def __init__(self, config, agent_status):
        super().__init__(config)
        self.agent_status = agent_status
        self.path = screenshots.archive(config)

    def status(self, db):
        info = screenshots.stats(self.path)
        state = "disabled"
        info["displays"] = []
        if os.name == "nt":
            try:
                info["displays"] = [dict(primary=s.primary, width=s.box[2]-s.box[0],
                                         height=s.box[3]-s.box[1], display=s.name)
                                    for s in screenshots.screen.displays()]
            except Exception:
                pass  # Disconnection must never prevent disable or erase.
        if os.name != "nt":
            state = "unavailable"
        elif info["enabled"]:
            agent = self.agent_status(db, self.config)
            if agent["stale"] or agent.get("status") == "stopped":
                state = "offline"
            elif control.paused_until(db):
                state = "paused"
            elif info["result"] in ("error", "space"):
                state = "error"
            elif not info["checked"] or (datetime.now(timezone.utc) -
                    datetime.fromisoformat(info["checked"])).total_seconds() > info["interval"] * 2 + 30:
                state = "waiting"
            else:
                state = "paused" if info["result"] in ("privacy", "idle") else "running"
        return dict(info, state=state)

    def execute(self, db, action, body):
        if action == "configure":
            if os.name != "nt":
                raise ValueError("截图采集仅支持 Windows。")
            validate(body.get("consent") is True)
            screenshots.configure(self.path, {k: v for k, v in body.items() if k != "consent"})
        elif action == "disable":
            validate(not body)
            screenshots.disable(self.path)
        elif action == "clear":
            validate(body == {"confirm": "clear-screenshots"})
            screenshots.disable(self.path, clear=True)
        else:
            raise PermissionError
        return {"ok": True}


class Registry:
    def __init__(self, config, agent_status):
        self.config = config
        self.sensors = {}
        self.locks = {}
        self.register(Activity(config, agent_status))
        self.register(Mail(config))
        self.register(Screenshots(config, agent_status))

    def register(self, sensor):
        if not re.fullmatch("[a-z][a-z0-9_]*", sensor.key) or sensor.key in self.sensors:
            raise ValueError("Invalid or duplicate sensor")
        if any(cap is not None and cap not in sensor.permissions for cap in sensor.actions.values()):
            raise ValueError("Missing permission")
        self.sensors[sensor.key] = sensor
        self.locks[sensor.key] = threading.Lock()

    def get(self, key):
        if key not in self.sensors:
            raise LookupError
        return self.sensors[key]

    @staticmethod
    def grants(db, sensor):
        return {key: settings.get_setting(db, f"dashboard.{sensor.key}.{key}",
                                         "1" if default else "0") == "1"
                for key, default in sensor.permissions.items()}

    def catalog(self, overview=False):
        result = []
        with closing(connect(self.config.database_path)) as db:
            for sensor in self.sensors.values():
                grants = self.grants(db, sensor)
                item = dict(id=sensor.key, name=sensor.title, description=sensor.description,
                            permissions=grants, actions=list(sensor.actions))
                try:
                    if not grants.get("history", True):
                        item["state"] = "hidden"
                    else:
                        item.update(sensor.status(db))
                        if overview and grants.get("overview", False):
                            item["summary"] = sensor.summary(db)
                            tip = proactive.suggestion(db, item, datetime.now().astimezone())
                            if tip:
                                item["suggestion"] = tip
                except (OSError, sqlite3.Error, ValueError):
                    item["state"] = "error"
                result.append(item)
        return dict(sensors=result, today=date.today().isoformat(), updated=datetime.now(timezone.utc).isoformat())

    def detail(self, key, days):
        sensor = self.get(key)
        validate(days in ("7", "14", "28", "90"))
        with closing(connect(self.config.database_path)) as db:
            if not self.grants(db, sensor).get("history"):
                raise PermissionError
            return sensor.detail(db, int(days))

    def command(self, key, action, body):
        sensor = self.get(key)
        if not self.locks[key].acquire(blocking=False):
            raise Busy
        try:
            with closing(connect(self.config.database_path)) as db:
                grants = self.grants(db, sensor)
                if action == "dismiss":
                    validate(not body and "suggestions" in sensor.permissions)
                    settings.set_setting(db, "dashboard.dismissed." + key, date.today().isoformat())
                    return {"dismissed": True}
                if action == "permission":
                    name = body.get("name")
                    validate(set(body) == {"name", "enabled"} and isinstance(name, str)
                             and name in grants and type(body["enabled"]) is bool)
                    settings.set_setting(db, f"dashboard.{key}.{name}", "1" if body["enabled"] else "0")
                    return self.grants(db, sensor)
                if action not in sensor.actions:
                    raise LookupError
                cap = sensor.actions[action]
                if (cap and not grants.get(cap)) or not grants.get("history", True):
                    raise PermissionError
                return sensor.execute(db, action, body)
        finally:
            self.locks[key].release()
