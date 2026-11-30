"""Startup policy for the public ledger view used by MCP."""
from __future__ import annotations

import ntpath
import os

from focusledger.services import redact
from focusledger.services.browser import parse_browser_context
from focusledger.services.classify import well_known_apps, well_known_sites

LEVELS = ("minimal", "standard", "full")
OTHER_APP = "(other app)"
OTHER_SITE = "(other site)"


class Privacy:
    def __init__(self, level, config):
        if level not in LEVELS:
            raise ValueError(f"Unknown MCP privacy level: {level}")
        self.level = level
        self.max_days = config.mcp_max_days
        self.blocklist = tuple(s.strip().casefold() for s in config.mcp_blocklist)
        self.username = os.environ.get("USERNAME") or os.environ.get("USER") or os.environ.get("LOGNAME") or ""
        self.apps = well_known_apps()
        self.sites = well_known_sites()
        self._aliases: dict[str, str] = {}

    def blocked(self, text):
        folded = str(text).casefold()
        return any(term in folded for term in self.blocklist)

    def window_site(self, segment):
        # An absence annotation can clear the classified site.
        return segment.get("site") or parse_browser_context(
            segment.get("process_name") or "", segment.get("window_title") or "").site

    def blocks_window(self, segment):
        if not self.blocklist:
            return False
        app = segment.get("process_name") or ""
        title = segment.get("window_title") or ""
        if self.blocked(app) or self.blocked(title):
            return True
        site = self.window_site(segment)
        return bool(site and self.blocked(site))

    def name(self, key, value):
        if not value or key not in ("process_name", "site"):
            return value
        app = key == "process_name"
        if app and value == "(unknown)":
            return value
        text = str(value)
        if app:
            text = ntpath.basename(text)
        known = self.apps if app else self.sites
        if (not self.blocked(value) and self.level != "minimal"
                and (self.level == "full" or str(value).casefold() in known)):
            return text
        return OTHER_APP if app else OTHER_SITE

    def user_text(self, text):
        return "[withheld]" if self.blocked(text) else redact.clean(str(text), self.username)

    def title(self, text):
        if self.level == "full" and not self.blocked(text):
            return redact.clean(str(text), self.username)
        return None

    def aliases(self, ids):
        for key in sorted(set(ids) - self._aliases.keys()):
            self._aliases[key] = f"Deliverable {len(self._aliases) + 1}"
        return self._aliases
