"""Cross-process collector controls, scoped to one SQLite ledger."""
from __future__ import annotations

import errno
import os
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from pathlib import Path

from focusledger.services.settings import get_setting, set_setting

PAUSE_KEY = "agent_pause_until"


@contextmanager
def collector_lock(database_path: Path):
    """A process-owned byte lock. Never delete the file (inode races on Unix)."""
    resolved = database_path.resolve()
    path = resolved.with_name(resolved.name + ".agent.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            yield False
            return
        # Closing the handle releases the lock, including on process termination.
        yield True


def collector_running(database_path: Path) -> bool:
    with collector_lock(database_path) as acquired:
        return not acquired


def pause(conn, duration: str, *, now: datetime | None = None) -> str:
    now = now or datetime.now().astimezone()
    if duration == "forever":
        value = duration
    elif duration == "tomorrow":
        # Resolve tomorrow in the local zone, even across daylight saving time.
        midnight = datetime.combine(now.date() + timedelta(days=1), time.min)
        value = midnight.astimezone().isoformat()
    else:
        minutes = int(duration)
        if minutes <= 0:
            raise ValueError("Pause duration must be positive")
        value = (now + timedelta(minutes=minutes)).isoformat()
    set_setting(conn, PAUSE_KEY, value)
    return value


def resume(conn) -> None:
    set_setting(conn, PAUSE_KEY, "")


def paused_until(conn, *, now: datetime | None = None) -> str | None:
    value = get_setting(conn, PAUSE_KEY)
    if not value or value == "forever":
        return value or None
    if datetime.fromisoformat(value) > (now or datetime.now().astimezone()):
        return value
    return None
