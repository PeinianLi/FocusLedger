"""Editable Markdown memories. Only the files determine the current entries."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from sqlite3 import Connection
from uuid import uuid4


FILES = ("agreements", "preferences", "goals", "notes")
MAX_ENTRIES = 200
MAX_TEXT = 300
_BULLET = re.compile(r"^([ \t]*[-*+]\s+)(.+)$")
_METADATA = re.compile(
    r"\s*<!--\s*id:(m_[\w-]+)\s+added:(\d{4}-\d{2}-\d{2})\s+by:(user|agent)"
    r"(?:\s+conv:(c_[0-9a-f]+))?\s*-->\s*$"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


@dataclass
class _Item:
    entry: dict
    line: int
    prefix: str
    ending: str
    tagged: bool

    def render(self) -> str:
        value = self.entry
        source = f" conv:{value['conversation_id']}" if value["conversation_id"] else ""
        return (f"{self.prefix}{value['text']} <!-- id:{value['id']} added:{value['added']} "
                f"by:{value['by']}{source} -->{self.ending}")


class _Document:
    def __init__(self, file: str, path: Path, original: bytes) -> None:
        self.file = file
        self.path = path
        self.original = original
        self.encoding = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
        self.lines = original.decode(self.encoding).splitlines(keepends=True)
        self.ending = next((line[len(line.rstrip("\r\n")):] for line in self.lines
                            if line.endswith(("\n", "\r"))), os.linesep)
        self.items: list[_Item] = []
        occurrences: dict[str, int] = {}
        for index, line in enumerate(self.lines):
            body = line.rstrip("\r\n")
            bullet = _BULLET.fullmatch(body)
            if not bullet:
                continue
            text = bullet[2].strip()
            match = _METADATA.search(text)
            if match:
                entry_id, added, by, conversation_id = match.groups()
                text = text[:match.start()].strip()
            else:
                # Untagged lines keep their identity across reads and unrelated edits.
                count = occurrences.get(text, 0)
                occurrences[text] = count + 1
                key = f"{file}\0{text}\0{count}".encode()
                entry_id = "m_" + hashlib.sha256(key).hexdigest()[:16]
                added, by, conversation_id = _now()[:10], "user", None
            if text:
                entry = dict(id=entry_id, file=file, text=text, by=by, added=added,
                             conversation_id=conversation_id)
                self.items.append(_Item(entry, index, bullet[1], line[len(body):], bool(match)))

    def replace(self, item: _Item | None, value: dict | None) -> bytes:
        lines = list(self.lines)
        for other in self.items:
            if other is item:
                if value is None:
                    lines[other.line] = ""
                else:
                    lines[other.line] = _Item(value, other.line, other.prefix, other.ending, True).render()
            elif not other.tagged:
                lines[other.line] = other.render()
        if item is None and value is not None:
            if lines and not lines[-1].endswith(("\r", "\n")):
                lines[-1] += self.ending
            lines.append(_Item(value, len(lines), "- ", self.ending, True).render())
        return "".join(lines).encode(self.encoding)


def _fingerprint(conn, file: str, digest: str) -> None:
    conn.execute(
        "INSERT INTO app_metadata(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (f"memory_sha256:{file}", digest, _now()),
    )


def _record(conn, op, file, entry_id=None, before=None, after=None, conversation_id=None, turn_id=None):
    change = dict(id="ml_" + uuid4().hex[:12], created_at=_now(), op=op, file=file,
                  entry_id=entry_id, before_text=before, after_text=after,
                  conversation_id=conversation_id, turn_id=turn_id, undone_at=None)
    conn.execute(
        "INSERT INTO memory_log(id,created_at,op,file,entry_id,before_text,after_text,"
        "conversation_id,turn_id,undone_at) VALUES (:id,:created_at,:op,:file,:entry_id,"
        ":before_text,:after_text,:conversation_id,:turn_id,:undone_at)", change,
    )
    return change


def _record_file_edit(conn, doc: _Document) -> None:
    """Identify edits to managed entries without copying the user's new text into the log."""
    by_id = {item.entry["id"]: item.entry["text"] for item in doc.items}
    untagged = {item.entry["text"] for item in doc.items if not item.tagged}
    previous = conn.execute(
        "SELECT entry_id, before_text, after_text FROM memory_log WHERE op <> 'user_edit' "
        "AND rowid IN (SELECT max(rowid) FROM memory_log WHERE file = ? AND entry_id IS NOT NULL "
        "AND undone_at IS NULL GROUP BY entry_id)", (doc.file,),
    )
    changed = []
    for entry_id, before, after in previous:
        if after is None:
            if entry_id in by_id or before in untagged:
                changed.append(entry_id)
        elif by_id.get(entry_id) != after and not (entry_id not in by_id and after in untagged):
            changed.append(entry_id)
    # A heading, a new handwritten line, or removed metadata is still an
    # observed file edit; it does not invalidate undo for unrelated entries.
    for entry_id in changed or [None]:
        _record(conn, "user_edit", doc.file, entry_id)


@contextmanager
def _documents(conn: Connection, config):
    if not getattr(config, "memory_enabled", True):
        raise ValueError("Memory is disabled.")
    directory = config.data_dir / "memory"
    directory.mkdir(parents=True, exist_ok=True)
    # Acquire the SQLite writer lock before reading any files. The savepoint
    # also works inside a caller's existing transaction.
    conn.execute("SAVEPOINT memory_files")
    try:
        conn.execute("UPDATE app_metadata SET value = value WHERE 0")
        documents = {}
        for file in FILES:
            path = directory / f"{file}.md"
            stored = conn.execute("SELECT value FROM app_metadata WHERE key = ?",
                                  (f"memory_sha256:{file}",)).fetchone()
            try:
                original = path.read_bytes()
            except FileNotFoundError:
                # Recreating the empty heading never restores a removed entry.
                try:
                    with path.open("x", encoding="utf-8") as output:
                        output.write(f"# {file.title()}\n\n")
                except FileExistsError:
                    pass
                original = path.read_bytes()
            document = _Document(file, path, original)
            digest = hashlib.sha256(original).hexdigest()
            if not stored or stored[0] != digest:
                if stored:
                    _record_file_edit(conn, document)
                _fingerprint(conn, file, digest)
            documents[file] = document
        yield documents
    except BaseException:
        conn.execute("ROLLBACK TO memory_files")
        raise
    finally:
        conn.execute("RELEASE memory_files")


def entries(conn: Connection, config) -> list[dict]:
    if not getattr(config, "memory_enabled", True):
        return []
    with _documents(conn, config) as docs:
        return [item.entry for doc in docs.values() for item in doc.items]


def read_entries(config, files=FILES):
    """Read existing Markdown without creating files or recording edits."""
    if not config.memory_enabled:
        return []
    found = []
    for file in files:
        path = config.data_dir / "memory" / f"{file}.md"
        try:
            original = path.read_bytes()
        except FileNotFoundError:
            continue
        found.extend(item.entry for item in _Document(file, path, original).items)
    return found[:MAX_ENTRIES]


def _find(docs, entry_id, expected):
    matches = [item for doc in docs.values() for item in doc.items if item.entry["id"] == entry_id]
    if expected:
        if expected.get("id", entry_id) != entry_id or expected.get("file") not in FILES:
            raise ValueError("Invalid original memory entry.")
        if not matches:
            matches = [item for item in docs[expected["file"]].items if not item.tagged
                       and item.entry["text"] == expected.get("text")]
        matches = [item for item in matches if item.entry["file"] == expected["file"]
                   and item.entry["text"] == expected.get("text")]
    if len(matches) != 1:
        raise ValueError("The memory entry changed, is missing, or is ambiguous.")
    return matches[0]


def _write(conn, doc, item, value):
    data = doc.replace(item, value)
    _fingerprint(conn, doc.file, hashlib.sha256(data).hexdigest())
    temp = tempfile.NamedTemporaryFile(dir=doc.path.parent, delete=False)
    name = Path(temp.name)
    try:
        with temp:
            temp.write(data)
        if not doc.path.exists() or doc.path.read_bytes() != doc.original:
            raise ValueError("The memory file changed during this edit. Please retry.")
        os.replace(name, doc.path)
    finally:
        name.unlink(missing_ok=True)


def apply(conn: Connection, config, operation: dict, *, by: str = "user", expected: dict | None = None,
          conversation_id: str | None = None, turn_id: str | None = None) -> dict:
    op = operation.get("op")
    if op not in ("add", "update", "delete") or by not in ("agent", "user"):
        raise ValueError("Invalid memory operation.")
    if "file" in operation and operation["file"] not in FILES:
        raise ValueError("Unknown memory file.")
    if conversation_id is not None and not re.fullmatch(r"c_[0-9a-f]+", conversation_id):
        raise ValueError("Invalid conversation metadata.")
    with _documents(conn, config) as docs:
        item = None
        if op == "add":
            file = operation.get("file")
            if file not in FILES:
                raise ValueError("Choose a memory file.")
            if sum(len(doc.items) for doc in docs.values()) >= MAX_ENTRIES:
                raise ValueError(f"Memory is limited to {MAX_ENTRIES} entries.")
        else:
            if by == "agent" and expected is None:
                raise ValueError("The original memory entry is required.")
            item = _find(docs, operation.get("id"), expected)
            file = item.entry["file"]
            if operation.get("file", file) != file:
                raise ValueError("The memory entry belongs to a different file.")
        entry_id = item.entry["id"] if item else "m_" + uuid4().hex[:12]
        before = item.entry["text"] if item else None
        value = None
        text = None
        if op != "delete":
            raw = operation.get("text")
            text = " ".join(raw.splitlines()).strip() if isinstance(raw, str) else ""
            if not text or len(text) > MAX_TEXT or "<!--" in text or "\x00" in text:
                raise ValueError(f"Use plain text between 1 and {MAX_TEXT} characters.")
            if any(other.entry["text"] == text for doc in docs.values() for other in doc.items):
                raise ValueError("This memory already exists.")
            added = item.entry["added"] if item else _now()[:10]
            value = dict(id=entry_id, text=text, added=added, by=by, conversation_id=conversation_id)
        change = _record(conn, op, file, entry_id, before, text, conversation_id, turn_id)
        _write(conn, docs[file], item, value)
        return change


def log(conn: Connection, config, limit: int = 50) -> list[dict]:
    if not getattr(config, "memory_enabled", True):
        return []
    with _documents(conn, config):
        return [dict(row) for row in conn.execute("SELECT * FROM memory_log ORDER BY rowid DESC LIMIT ?",
                                                  (limit,))]


def undo(conn: Connection, config, log_id: str) -> dict:
    with _documents(conn, config) as docs:
        row = conn.execute("SELECT * FROM memory_log WHERE id = ?", (log_id,)).fetchone()
        if row is None or row["undone_at"] or row["op"] == "user_edit":
            raise ValueError("This memory log entry cannot be undone.")
        newer = conn.execute(
            "SELECT 1 FROM memory_log WHERE entry_id = ? AND undone_at IS NULL "
            "AND rowid > (SELECT rowid FROM memory_log WHERE id = ?) LIMIT 1",
            (row["entry_id"], log_id),
        ).fetchone()
        if newer:
            raise ValueError("The memory entry has changed since this operation.")
        doc = docs[row["file"]]
        item = None
        if row["after_text"] is not None:
            expected = dict(file=doc.file, text=row["after_text"], id=row["entry_id"])
            item = _find(docs, row["entry_id"], expected)
        elif any(other.entry["id"] == row["entry_id"] or other.entry["text"] == row["before_text"]
                 for other in doc.items):
            raise ValueError("The deleted memory already exists.")
        value = None
        if row["before_text"] is not None:
            value = dict(id=row["entry_id"], text=row["before_text"], by="user",
                         added=item.entry["added"] if item else row["created_at"][:10],
                         conversation_id=None)
        undone_at = _now()
        conn.execute("UPDATE memory_log SET undone_at=? WHERE id=?", (undone_at, log_id))
        _write(conn, doc, item, value)
        return {**dict(row), "undone_at": undone_at}
