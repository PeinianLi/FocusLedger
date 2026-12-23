"""Windows notification-area controller. All shell integration stays optional."""
from __future__ import annotations

import hashlib
import logging
import threading
import time
import webbrowser
from contextlib import ExitStack, closing
from datetime import date, datetime, timezone
from pathlib import Path

from focusledger.agent.control import collector_running, pause, paused_until, resume
from focusledger.agent.heartbeat import heartbeat_stale_after, latest_heartbeat
from focusledger.agent.runner import AgentRunOptions, request_stop, run_agent
from focusledger.config import AppConfig, default_data_dir
from focusledger.db.connection import connect
from focusledger.server.app import STATIC_ROOT, create_server
from focusledger.services import autostart, proactive, screenshots
from focusledger.services.settings import get_setting, set_setting

LOG = logging.getLogger(__name__)


def badge(color: str | None = None):
    """Render the dashboard mark at Windows icon sizes using only Pillow."""
    from xml.etree import ElementTree

    from PIL import Image, ImageDraw

    # The bundled SVG uses one rounded tile and two polygons in a 34-unit square.
    # Supersample before Windows selects a small icon for the current display.
    svg = ElementTree.parse(STATIC_ROOT / "focusledger.svg").getroot()
    tile, *strokes = svg
    scale = 16
    side = int(svg.get("width")) * scale
    image = Image.new("RGBA", (side, side))
    draw = ImageDraw.Draw(image)
    x, y, w, h, r = (int(tile.get(k)) * scale for k in ("x", "y", "width", "height", "rx"))
    draw.rounded_rectangle((x, y, x + w - 1, y + h - 1), radius=r, fill=tile.get("fill"))
    for stroke in strokes:
        points = [int(n) * scale for n in stroke.get("points").replace(",", " ").split()]
        draw.polygon(points, fill=stroke.get("fill"))
    if color:
        # Leave the F unobstructed. The outline separates the dot from the tile.
        draw.ellipse((21 * scale, 21 * scale, 33 * scale, 33 * scale),
                     fill=color, outline=strokes[0].get("fill"), width=scale)
    return image.resize((256, 256), Image.Resampling.LANCZOS)


def _shortcut_icon(data: Path) -> Path:
    # A new filename also refreshes Explorer's cached legacy blue F.
    path = data / "focusledger-mint.ico"
    badge().save(path, sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)])
    return path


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
    icon_path = _shortcut_icon(data)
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


def _tray_name(cfg):
    key = str(cfg.database_path.resolve()).casefold().encode("utf-8")
    return "Local\\FocusLedger-" + hashlib.sha256(key).hexdigest()[:32]


def request_test_notification(cfg):
    """Use the running tray, without launching another collector or opening a dashboard."""
    import win32event
    import pywintypes

    name = _tray_name(cfg)
    with ExitStack() as stack:
        try:
            request = win32event.OpenEvent(win32event.EVENT_MODIFY_STATE, False, name + "-test")
            stack.callback(request.Close)
            response = win32event.OpenEvent(win32event.SYNCHRONIZE | win32event.EVENT_MODIFY_STATE,
                                            False, name + "-notified")
            stack.callback(response.Close)
        except pywintypes.error as exc:
            raise RuntimeError("请先启动或重启新版 FocusLedger 托盘。") from exc
        win32event.ResetEvent(response)
        win32event.SetEvent(request)
        if win32event.WaitForSingleObject(response, 8000) != win32event.WAIT_OBJECT_0:
            raise RuntimeError("托盘没有确认发送，请检查托盘状态。")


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
        with closing(connect(cfg.database_path)) as db:
            self.desktop_reminders = proactive.desktop_enabled(db)
        item, menu = pystray.MenuItem, pystray.Menu
        controls = menu(
            item(lambda _: self.label, None, enabled=False),
            menu.SEPARATOR,
            item("打开看板", self.action(self.dashboard.open), default=True),
            item("询问本地助手", self.action(lambda: self.dashboard.open(True))),
            menu.SEPARATOR,
            item("Windows 主动提醒", self.action(self.toggle_reminders),
                 checked=lambda _: self.desktop_reminders),
            item("发送测试通知", self.action(self.test_notification)),
            menu.SEPARATOR,
            item("启动采集", self.action(self.start), visible=lambda _: self.kind == "stopped"),
            item("暂停采集", menu(
                item("15 分钟", self.action(lambda: self.set_pause("15"))),
                item("1 小时", self.action(lambda: self.set_pause("60"))),
                item("到明天零点", self.action(lambda: self.set_pause("tomorrow"))),
                item("直到手动恢复", self.action(lambda: self.set_pause("forever"))),
            )),
            item("恢复采集", self.action(lambda: self.set_pause(None))),
            item("回看本机截图", self.action(self.review_screens)),
            item("停止截图", self.action(self.stop_screens), visible=lambda _: "截图已开启" in self.label),
            menu.SEPARATOR,
            item("登录时自动启动", self.action(self.toggle_login),
                 checked=lambda _: self.autostart.installed),
            item("退出并停止采集", self.action(self.quit)),
        )
        self.icon = pystray.Icon("FocusLedger", badge(), "FocusLedger", controls)

    def notify(self, text):
        try:
            self.icon.notify(str(text)[:240], "FocusLedger")
            return True
        except Exception:
            LOG.exception("Could not send notification")
            return False

    def test_notification(self):
        return self.notify(proactive.TEST_MESSAGE)

    def toggle_reminders(self):
        with closing(connect(self.cfg.database_path)) as db:
            enabled = not proactive.desktop_enabled(db)
            set_setting(db, proactive.DESKTOP_SETTING, "1" if enabled else "0")
            self.desktop_reminders = enabled
        self.icon.update_menu()

    def check_reminders(self):
        from focusledger.platform.screen_windows import unlocked
        from focusledger.server.app import _agent_status
        from focusledger.services.sensors import Registry

        if not self.desktop_reminders or not unlocked():
            return
        def send(text):
            return not self.closing.is_set() and unlocked() and not paused_until(db) and self.notify(text)
        with closing(connect(self.cfg.database_path)) as db:
            if not paused_until(db):
                proactive.notify_desktop(db, Registry(self.cfg, _agent_status),
                                         datetime.now().astimezone(), send)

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

    def review_screens(self):
        import subprocess
        import sys
        subprocess.Popen([sys.executable, "-B", "-m", "focusledger.services.screen_viewer"],
                         creationflags=subprocess.CREATE_NO_WINDOW)

    def stop_screens(self):
        screenshots.disable(screenshots.archive(self.cfg))
        self.notify("已停止截图，桌面活动采集设置不变。")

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

    def monitor(self, open_event, start_event, test, notified):
        import win32event

        next_reminder = time.monotonic() + 60

        while not self.closing.wait(1):
            try:
                if win32event.WaitForSingleObject(open_event, 0) == 0:
                    self.dashboard.open()
                if win32event.WaitForSingleObject(start_event, 0) == 0:
                    self.start()
                if win32event.WaitForSingleObject(test, 0) == win32event.WAIT_OBJECT_0:
                    if self.test_notification():
                        win32event.SetEvent(notified)
                status = state(self.cfg)
                if status[0] == "running" and time.monotonic() >= next_reminder:
                    next_reminder = time.monotonic() + 300
                    try:
                        self.check_reminders()
                    except Exception:
                        LOG.warning("Skipped desktop reminder check")
                try:
                    if screenshots.enabled(screenshots.archive(self.cfg)):
                        status = (status[0], status[1] + " · 截图已开启")
                except Exception:
                    status = (status[0], status[1] + " · 截图库不可用")
                if status == (self.kind, self.label):
                    continue
                old = self.kind
                self.kind, self.label = status
                color = {"paused": "#FFB84C", "error": "#FF6868", "running": None}
                self.icon.icon = badge(color.get(self.kind, "#A9BCC9"))
                self.icon.title = "FocusLedger · " + self.label
                self.icon.update_menu()
                if self.kind in ("paused", "error") or (old == "paused" and self.kind == "running"):
                    self.notify(self.label)
            except Exception:
                LOG.exception("Tray status update failed")
                self.closing.wait(5)

    def run(self, open_event, start_event, open_dashboard, test, notified):
        monitor = threading.Thread(target=self.monitor, args=(open_event, start_event, test, notified), daemon=True)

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

    name = _tray_name(cfg)
    opened = win32event.CreateEvent(None, False, False, name + "-open")
    existing = win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS
    start = win32event.CreateEvent(None, False, False, name + "-start")
    try:
        if existing:
            win32event.SetEvent(opened if open_dashboard else start)
            return
        with ExitStack() as stack:
            test = win32event.CreateEvent(None, False, False, name + "-test")
            stack.callback(test.Close)
            notified = win32event.CreateEvent(None, False, False, name + "-notified")
            stack.callback(notified.Close)
            Tray(cfg).run(opened, start, open_dashboard, test, notified)
    except Exception:
        LOG.exception("Windows notification area app failed")
        raise
    finally:
        opened.Close()
        start.Close()
