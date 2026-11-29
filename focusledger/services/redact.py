"""Redact personal information in text before disclosing it over local MCP."""
from __future__ import annotations

import ntpath
import re
from datetime import date
from urllib.parse import urlsplit

_EMAIL = re.compile(r"[\w.!#$%&'*+/=?^_{}~-]+@[\w.-]+\.[\w-]+", re.UNICODE)
_URL_PATTERN = r"[a-z][a-z0-9+.-]*://[^\s<>\"'\x00-\x1f]+"
_URL = re.compile(_URL_PATTERN, re.I)
# A separator and the following directory components are consumed together,
# including spaces within a directory. Keep only the final component.
_PATH = (r"(?:[a-z]:[\\/]|\\\\|(?<!\w)(?:~|\.\.?)?/(?!/)|"
         r"(?<![\w/])[\w.-]+[\\/])(?:[^<>:\"'|?*\r\n\\/]*?[^<>:\"'|?*\s\\/][\\/])*[^<>:\"'|?*\r\n\\/\s]*")

# Recognize pasted credentials before relative paths: base64 can itself contain '/'.
_BASE64 = r"(?<![\w/])(?=[A-Za-z0-9+/=]{20,}(?![\w/]))[A-Za-z0-9+]{8,}/[A-Za-z0-9+/]{8,}={0,2}(?![\w/])"
_PREFIXED = r"(?<!\w)(?:sk[-_]|gh[pousr]_|github_pat_|AKIA|AIza|xox[bpars]-)[A-Za-z0-9_./+=-]{12,}"
_LOCATIONS = re.compile(rf"(?P<key>{_PREFIXED})|(?P<base64>{_BASE64})|(?P<path>{_PATH})", re.I)
_SECRET = re.compile(
    r"(?<![\w])(?:sk[-_]|gh[pousr]_|github_pat_|AKIA|AIza|xox[bpars]-)[A-Za-z0-9_./+=-]{12,}"
    r"|(?<![\w])(?:[0-9a-fA-F]{20,}|[A-Za-z0-9_+/=-]{20,})(?![\w])"
)
_NUMBERS = re.compile(r"(?<!\d)(?P<date>\d{4}-\d{2}-\d{2})(?![-\d])|(?<!\d)\d(?:[ -]?\d){5,}(?!\d)")


def _location(match):
    text = match.group()
    if match.lastgroup == "key":
        return "[token]"
    if match.lastgroup == "base64":
        if any(c.isdigit() for c in text) or text.endswith("="):
            return "[token]"
        return ntpath.basename(text)
    return ntpath.basename(text)


def _public_url(text):
    try:
        url = urlsplit(text)
        host = url.hostname
        if not host or url.scheme.lower() == "file":
            return _plain(ntpath.basename(url.path))
        if ":" in host:
            host = f"[{host}]"
        return f"{url.scheme}://{host}"
    except ValueError:
        return "[withheld]"


def _number(match):
    if match.lastgroup == "date":
        try:
            date.fromisoformat(match.group())
            return match.group()
        except ValueError:
            pass
    return "[number]"


def _token(match):
    value = match.group()
    if re.fullmatch(r"\d+(?:-\d+)*", value):
        return "[number]"
    if (re.fullmatch(r"[a-fA-F0-9]+", value) or not value.isalpha()
            or (not value.islower() and not value.isupper())):
        return "[token]"
    return value


def _plain(text):
    text = _EMAIL.sub("[email]", _LOCATIONS.sub(_location, text))
    return _NUMBERS.sub(_number, _SECRET.sub(_token, text))


def clean(text: str, username: str = "") -> str:
    if text == "[private browsing]":
        return text
    parts = []
    end = 0
    for match in _URL.finditer(text):
        parts.extend((_plain(text[end:match.start()]), _public_url(match.group())))
        end = match.end()
    parts.append(_plain(text[end:]))
    text = "".join(parts)
    if username:
        text = re.sub(r"(?<!\w)" + re.escape(username) + r"(?!\w)", "[user]", text, flags=re.I)
    return text[:80]
