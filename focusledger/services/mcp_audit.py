"""Local, size-limited JSONL audit trail for MCP tool calls."""
from __future__ import annotations

import json
import math
import os
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone

FILENAME = "mcp_audit.jsonl"
MAX_BYTES = 5 * 1024 * 1024


@contextmanager
def _locked(root):
    # A separate inode stays locked across the rename of the audit file.
    with (root / (FILENAME + ".lock")).open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield  # Closing the file releases the OS lock, including after exceptions.


def _json_value(value):
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {k: _json_value(v) for k, v in value.items()}
    return value


def append(root, *, client, privacy, tool, arguments, response_bytes, error):
    name, version = client.get("name"), client.get("version")
    record = dict(utc=datetime.now(timezone.utc).isoformat(), client_name=name if isinstance(name, str) else "",
                  client_version=version if isinstance(version, str) else "", privacy=privacy, tool=tool,
                  arguments=_json_value(arguments), response_bytes=response_bytes, error=error)
    line = (json.dumps(record, ensure_ascii=True, allow_nan=False) + "\n").encode("ascii")
    root.mkdir(parents=True, exist_ok=True)
    path = root / FILENAME
    with _locked(root):
        if path.exists():
            info = path.stat()
            if not info.st_mode & 0o222:
                raise PermissionError("The audit file is read-only")
            if info.st_size + len(line) > MAX_BYTES:
                path.replace(root / (FILENAME + ".1"))
        with path.open("ab") as stream:
            stream.write(line)
            stream.flush()
            os.fsync(stream.fileno())


def recent(root, limit=20):
    if limit < 0:
        raise ValueError("limit must be nonnegative")
    if not limit or not root.is_dir():
        return []
    if not any((root / (FILENAME + suffix)).exists() for suffix in ("", ".1", ".lock")):
        return []
    rows = deque(maxlen=limit)
    with _locked(root):
        for suffix in (".1", ""):
            path = root / (FILENAME + suffix)
            if path.exists():
                with path.open(encoding="utf-8") as stream:
                    rows.extend(json.loads(line) for line in stream if line.strip())
    return list(rows)
