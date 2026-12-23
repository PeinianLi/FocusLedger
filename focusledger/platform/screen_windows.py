"""Visible, opt-in desktop sampling. Only the capture thread enters per-monitor DPI mode."""
from __future__ import annotations

import ctypes
import re
from contextlib import contextmanager
from dataclasses import dataclass

from focusledger.services.privacy import PRIVATE_BROWSER_TITLE, _title_marks_private, sanitize_snapshot


@dataclass(frozen=True)
class Display:
    name: str
    primary: bool
    box: tuple[int, int, int, int]


@contextmanager
def physical_pixels():
    switch = ctypes.WinDLL("user32", use_last_error=True).SetThreadDpiAwarenessContext
    switch.argtypes, switch.restype = [ctypes.c_void_p], ctypes.c_void_p
    previous = switch(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    if not previous:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        switch(previous)


def layout():
    import win32api
    result = []
    for handle, _, _ in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(handle)
        result.append(Display(info["Device"], bool(info["Flags"] & 1), tuple(info["Monitor"])))
    return sorted(result, key=lambda d: (not d.primary, d.name))


def displays():
    with physical_pixels():
        return layout()


def split(desktop, screens, primary_only):
    # PIL's (0, 0) is the virtual desktop's top left, not the primary monitor's.
    left = min(s.box[0] for s in screens)
    top = min(s.box[1] for s in screens)
    right = max(s.box[2] for s in screens)
    bottom = max(s.box[3] for s in screens)
    if desktop.size != (right - left, bottom - top):
        raise ValueError("display layout changed")
    for screen in screens:
        if not primary_only or screen.primary:
            x, y, r, b = screen.box
            yield screen, desktop.crop((x-left, y-top, r-left, b-top))


def unlocked():
    import win32service
    import pywintypes
    try:
        desk = win32service.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
    except pywintypes.error:  # Secure desktop or Windows lock.
        return False
    try:
        return win32service.GetUserObjectInformation(desk, 2).casefold() == "default"
    finally:
        desk.CloseDesktop()


# Conservative best effort. An unrelated visible window on the second monitor
# matters too. Never record or log these titles.
SENSITIVE = re.compile(
    r"password|passkey|bitwarden|1password|keepass|lastpass|windows security|"
    r"security code|verification code|one.time code|authenticator|api keys?|"
    r"密码|密钥|验证码|动态口令|隐身|私密浏览|私密窗口|无痕|屏幕截图回看",
    re.I,
)


def sensitive(text):
    return bool(_title_marks_private(text) or SENSITIVE.search(text or ""))


def safe_desktop():
    import win32gui
    if not unlocked() or not win32gui.GetForegroundWindow():
        return False
    blocked = False

    def check(handle, _):
        nonlocal blocked
        if not blocked and win32gui.IsWindowVisible(handle) and not win32gui.IsIconic(handle):
            blocked = sensitive(win32gui.GetWindowText(handle))
        return True

    win32gui.EnumWindows(check, None)
    return not blocked


def capture(snapshot, primary_only):
    from PIL import ImageGrab
    if not snapshot or not snapshot.process_name or not snapshot.window_handle:
        return []
    title = sanitize_snapshot(snapshot).window_title
    if title == PRIVATE_BROWSER_TITLE or sensitive(title) or sensitive(snapshot.process_name):
        return []
    with physical_pixels():
        if not safe_desktop():
            return []
        before = layout()
        if not before or not before[0].primary:
            return []
        if primary_only:
            with ImageGrab.grab() as desktop:
                x, y, r, b = before[0].box
                if desktop.size != (r-x, b-y) or layout() != before or not safe_desktop():
                    return []
                return [(before[0], desktop.copy())]
        with ImageGrab.grab(all_screens=True) as desktop:
            if layout() != before or not safe_desktop():
                return []
            return list(split(desktop, before, False))


def protect(data):
    import win32crypt
    # Current Windows user, no prompt or plaintext temporary files.
    return win32crypt.CryptProtectData(data, "FocusLedger", None, None, None, 1)


def unprotect(data):
    import win32crypt
    return win32crypt.CryptUnprotectData(data, None, None, None, 1)[1]
