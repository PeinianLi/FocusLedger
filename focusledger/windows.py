"""Windows notification-area controller. All shell integration stays optional."""
from __future__ import annotations

import hashlib
import logging
import threading
import time
import webbrowser
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from focusledger.agent.control import collector_running, pause, paused_until, resume
from focusledger.agent.heartbeat import heartbeat_stale_after, latest_heartbeat
from focusledger.agent.runner import AgentRunOptions, request_stop, run_agent
from focusledger.config import AppConfig, default_data_dir
from focusledger.db.connection import connect
from focusledger.server.app import create_server
from focusledger.services import autostart
from focusledger.services.settings import get_setting

LOG = logging.getLogger(__name__)


def badge(color: str = "#39DFBA"):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((1, 1, 62, 62), radius=15, fill="#10263E")
    draw.rectangle((15, 14, 23, 49), fill="white")
    draw.rectangle((22, 14, 48, 21), fill="white")
    draw.rectangle((22, 29, 40, 36), fill="white")
    draw.ellipse((37, 38, 53, 54), fill=color)
    return image


def create_shortcut(desktop: Path | None = None) -> Path:
    from win32com.client.dynamic import Dispatch
    from win32com.shell import shell, shellcon

    if desktop is None:
        desktop = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, 0, 0))
    path = desktop / "FocusLedger.lnk"
    link = Dispatch("WScript.Shell").CreateShortcut(str(path))
    if path.exists() and "-m focusledger tray" not in link.Arguments:
        raise FileExistsError(f"Unrelated shortcut already exists: {path}")
    data = default_data_dir().resolve()
    data.mkdir(parents=True, exist_ok=True)
    icon_path = data / "focusledger-tray.ico"
    badge().save(icon_path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])
    exe, arguments, working_dir = autostart.windows_launch(data, dashboard=True)
    link.TargetPath = exe
    link.Arguments = arguments
    link.WorkingDirectory = working_dir
    link.IconLocation = str(icon_path) + ",0"
    link.Description = "FocusLedger · 打开本地看板"
    link.Save()
    return path


class Dashboard:
    """Start one loopback server on demand and reuse it until tray exit."""

    def __init__(self, cfg: AppConfig):
        self.cfg = cfg
        self.server = None
        self.lock = threading.Lock()

    def open(self, analyst: bool = False):
        with self.lock:
            if self.server is None:
                self.server = create_server(self.cfg, date.today())
                threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.server.initial_day = date.today()
            url = self.server.url + ("#analyst" if analyst else "")
        if not webbrowser.open(url):
            raise RuntimeError(f"请在浏览器中打开 {url}")

    def close(self):
        with self.lock:
            if self.server is not None:
                self.server.shutdown()
                self.server.server_close()
                self.server = None


def supervise(cfg: AppConfig, closing_app: threading.Event, notice) -> None:
    """Retry exceptions only. A normal stop or a busy lock is final."""
    for delay in (5, 20, 60, None):
        if closing_app.is_set():
            return
        try:
            run_agent(cfg, AgentRunOptions())
            return
        except Exception:
            LOG.exception("Collector failed")
        if delay is None:
            notice("采集器连续启动失败，已停止重试。请查看日志。")
            return
        notice(f"采集异常，{delay} 秒后重试")
        if closing_app.wait(delay):
            return
        with closing(connect(cfg.database_path)) as conn:
            if get_setting(conn, "agent_stop_requested") == "true":
                return


def state(cfg: AppConfig) -> tuple[str, str]:
    with closing(connect(cfg.database_path)) as conn:
        until = paused_until(conn)
        beat = latest_heartbeat(conn)
    if not collector_running(cfg.database_path):
        return "stopped", "已停止" + (" · 暂停设置保留" if until else "")
    if not beat:
        return "starting", "正在启动"
    stamp = datetime.fromisoformat(beat["timestamp"])
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - stamp
    if age.total_seconds() > heartbeat_stale_after(cfg.poll_interval_seconds):
        return "error", "采集器心跳超时"
    if beat["status"] == "error":
        return "error", "采集出错 · 请查看日志"
    if until:
        if beat["status"] != "paused":
            return "waiting", "正在暂停"
        suffix = "" if until == "forever" else datetime.fromisoformat(until).astimezone().strftime("至 %m/%d %H:%M")
        return "paused", "已暂停" + suffix
    if beat["status"] != "running":
        return "starting", "正在启动"
    return "running", "正在采集"


class Tray:
    def __init__(self, cfg: AppConfig):
        import pystray

        self.cfg = cfg
        self.dashboard = Dashboard(cfg)
        self.closing = threading.Event()
        self.worker = None
        self.guard = threading.Lock()
        self.kind, self.label = "starting", "正在检查"
        self.autostart = autostart.status()
        item, menu = pystray.MenuItem, pystray.Menu
        controls = menu(
            item(lambda _: self.label, None, enabled=False),
            menu.SEPARATOR,
            item("打开看板", self.action(self.dashboard.open), default=True),
            item("询问本地助手", self.action(lambda: self.dashboard.open(True))),
            menu.SEPARATOR,
            item("启动采集", self.action(self.start), visible=lambda _: self.kind == "stopped"),
            item("暂停采集", menu(
                item("15 分钟", self.action(lambda: self.set_pause("15"))),
                item("1 小时", self.action(lambda: self.set_pause("60"))),
                item("到明天零点", self.action(lambda: self.set_pause("tomorrow"))),
                item("直到手动恢复", self.action(lambda: self.set_pause("forever"))),
            )),
            item("恢复采集", self.action(lambda: self.set_pause(None))),
            menu.SEPARATOR,
            item("登录时自动启动", self.action(self.toggle_login),
                 checked=lambda _: self.autostart.installed),
            item("退出并停止采集", self.action(self.quit)),
        )
        self.icon = pystray.Icon("FocusLedger", badge(), "FocusLedger", controls)

    def notify(self, text):
        try:
            self.icon.notify(str(text)[:240], "FocusLedger")
        except Exception:
            LOG.exception("Could not send notification")

    def action(self, fn):
        def invoke(icon, item):
            try:
                fn()
            except Exception as exc:
                LOG.exception("Tray command failed")
                self.notify(str(exc))
        return invoke

    def start(self):
        with self.guard:
            if self.closing.is_set() or (self.worker and self.worker.is_alive()):
                return
            self.worker = threading.Thread(target=supervise, args=(self.cfg, self.closing, self.notify),
                                           name="collector", daemon=True)
            self.worker.start()

    def set_pause(self, duration):
        with closing(connect(self.cfg.database_path)) as conn:
            if duration:
                pause(conn, duration)
            else:
                resume(conn)
        if not duration:
            self.start()

    def toggle_login(self):
        current = autostart.status()
        if current.detail.startswith("query failed"):
            raise RuntimeError(current.detail)
        self.autostart = (autostart.uninstall() if current.installed
                          else autostart.install(self.cfg))
        self.notify("已开启登录自启" if self.autostart.installed else "已关闭登录自启")

    def quit(self):
        self.closing.set()
        try:
            request_stop(self.cfg)
        finally:
            self.icon.stop()

    def monitor(self, open_event, start_event):
        import win32event

        while not self.closing.wait(1):
            try:
                if win32event.WaitForSingleObject(open_event, 0) == 0:
                    self.dashboard.open()
                if win32event.WaitForSingleObject(start_event, 0) == 0:
                    self.start()
                status = state(self.cfg)
                if status == (self.kind, self.label):
                    continue
                old = self.kind
                self.kind, self.label = status
                color = {"paused": "#FFB84C", "error": "#FF6868", "running": "#39DFBA"}
                self.icon.icon = badge(color.get(self.kind, "#A9BCC9"))
                self.icon.title = "FocusLedger · " + self.label
                self.icon.update_menu()
                if self.kind in ("paused", "error") or (old == "paused" and self.kind == "running"):
                    self.notify(self.label)
            except Exception:
                LOG.exception("Tray status update failed")
                self.closing.wait(5)

    def run(self, open_event, start_event, open_dashboard):
        monitor = threading.Thread(target=self.monitor, args=(open_event, start_event), daemon=True)

        def ready(icon):
            icon.visible = True
            if open_dashboard:
                import win32event
                win32event.SetEvent(open_event)
            else:
                self.start()
            monitor.start()

        try:
            self.icon.run(setup=ready)
        finally:
            self.closing.set()
            if monitor.is_alive():
                monitor.join(timeout=3)
            if self.worker:
                self.worker.join(timeout=3)
            self.dashboard.close()


def run_tray(cfg: AppConfig, *, open_dashboard: bool = False):
    """A second invocation signals the existing tray in this desktop session."""
    import win32api
    import win32event
    import winerror

    key = str(cfg.database_path.resolve()).casefold().encode("utf-8")
    name = "Local\\FocusLedger-" + hashlib.sha256(key).hexdigest()[:32]
    opened = win32event.CreateEvent(None, False, False, name + "-open")
    existing = win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS
    start = win32event.CreateEvent(None, False, False, name + "-start")
    try:
        if existing:
            win32event.SetEvent(opened if open_dashboard else start)
            return
        Tray(cfg).run(opened, start, open_dashboard)
    except Exception:
        LOG.exception("Windows notification area app failed")
        raise
    finally:
        opened.Close()
        start.Close()
