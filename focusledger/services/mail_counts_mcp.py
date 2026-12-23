"""Dedicated mail MCP. Counts by default, read-only inbox with explicit --read-inbox."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys

from focusledger.config import load_config
from focusledger.services import mail_inbox_mcp as inbox, mail_reader, mail_sensor, mcp

DESCRIPTION = (
    "只用于统计历史收发量。要查具体邮件或待办，优先用 mail_list（若有），其结果已含数量。"
    "默认今天、全部已授权账号。周一为每周起点。只读快照，不能查主题、发件人或正文。"
    "回答时标明数据截止时间。未同步不能说没有邮件，覆盖不全时只报告已记录数量。"
)
PERIODS = ("today", "yesterday", "this_week", "last_week", "last_7_days", "last_30_days")
TOOL = {
    "name": "mail_counts",
    "description": DESCRIPTION,
    "inputSchema": {
        "type": "object", "additionalProperties": False,
        "properties": {
            "period": {"type": "string", "enum": list(PERIODS)},
            "account": {"type": "string", "description": "可选，本地邮箱别名。查全部时省略。"},
        },
    },
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False,
                    "idempotentHint": True},
}


def _range(today, period):
    monday = today - timedelta(days=today.weekday())
    yesterday = today - timedelta(days=1)
    return {
        "today": (today, today),
        "yesterday": (yesterday, yesterday),
        "this_week": (monday, today),
        "last_week": (monday - timedelta(days=7), monday - timedelta(days=1)),
        "last_7_days": (today - timedelta(days=6), today),
        "last_30_days": (today - timedelta(days=29), today),
    }[period]


def _summary(row, first, last, daily, now):
    # Report the last successful read separately from the most recent attempt.
    read = datetime.fromisoformat(row["last_read"]) if row["last_read"] else None
    if read is not None and (read.tzinfo is None or read > now):
        read = None
    result = {"account": row["alias"], "as_of_local": (
        read.astimezone().isoformat(timespec="minutes") if read else None)}
    if not read or read.astimezone().date() < first:
        return dict(result, coverage="未同步", inbox=None, sent=None)
    scan = row["last_scan"]
    start = datetime.combine(first, datetime.min.time()).astimezone(timezone.utc)
    covered = (scan and scan["state"] == "read" and scan["at"] == row["last_read"]
               and read - timedelta(days=scan["days"]) <= start
               and read.astimezone().date() > last)
    return dict(result, coverage="已覆盖所选日期" if covered else "仅部分快照",
                inbox=sum(day["inbox"] for day in daily), sent=sum(day["sent"] for day in daily))


def _reply(message, error=False):
    return {"isError": error, "content": [{"type": "text", "text": message}]}


class MailCountsServer(mcp.McpServer):
    """Reuse the ledger's handshake, audit and read-only connection, isolate dispatch."""

    def __init__(self, config, accounts, *, read_inbox=False, original_mail=False):
        if original_mail and not read_inbox:
            raise ValueError("Original mail requires the read-only inbox")
        super().__init__(config, privacy="full" if original_mail else "minimal")
        for alias in accounts:
            mail_sensor.validate_alias(alias)
        self.accounts = tuple(dict.fromkeys(a for a in accounts if original_mail or not self._privacy.blocked(a)))
        self.inbox = (inbox.Inbox(config, self.accounts, self._privacy, original=original_mail)
                      if read_inbox else None)
        self.definitions = [TOOL]
        if self.inbox:
            self.definitions.extend(self.inbox.tools())
        self._tools = {tool["name"] for tool in self.definitions}

    def _instructions(self):
        if not self.inbox:
            return DESCRIPTION
        return self.definitions[1]["description"]

    def _call(self, method, params, modern):
        if method in ("ping", "server/discover"):
            return super()._call(method, params, modern)
        if method == "tools/list":
            return {"tools": self.definitions}
        if method != "tools/call":
            raise mcp._RpcError(mcp.METHOD_NOT_FOUND, "Unknown method")
        return self._call_tool(params)

    def _authorized(self):
        with closing(self._open()) as db:
            grants = mail_reader.permission(db)
        allowed = all(grants[k] for k in ("overview", "history", "analyst", "outlook"))
        if not allowed and self.inbox:
            self.inbox.refs.clear()
        return allowed

    def _content(self, name, args):
        try:
            if not self._authorized():
                return _reply("FocusLedger 邮件权限已关闭。", True)
            result = self.inbox.query(name, args)
            if not self._authorized():
                return _reply("FocusLedger 邮件权限已关闭。", True)
            packed = inbox.pack_result(name, args, result)
            return _reply(json.dumps(packed, ensure_ascii=False, separators=(",", ":")))
        except mcp._RpcError:
            raise
        except Exception:
            return _reply("无法读取收件箱。请确认已打开经典 Outlook、账号已绑定且允许只读查信。", True)

    def _call_tool(self, params):
        args = params.get("arguments", {})
        if self.inbox and params.get("name") in ("mail_list", "mail_read"):
            return self._content(params["name"], args)
        if (params.get("name") != TOOL["name"] or not isinstance(args, dict)
                or set(args) - {"period", "account"} or args.get("period", "today") not in PERIODS
                or ("account" in args and args["account"] not in self.accounts)):
            raise mcp._RpcError(mcp.INVALID_PARAMS, "Unsupported mail query")
        selected = (args["account"],) if "account" in args else self.accounts
        try:
            if not self._authorized():
                return _reply("FocusLedger 邮件权限已关闭。", True)
            return self.counts(args.get("period", "today"), selected, datetime.now(timezone.utc))
        except (mcp.LedgerUnavailable, sqlite3.Error, OSError, ValueError, KeyError, TypeError, OverflowError):
            return _reply("无法读取本地邮件统计，请检查 FocusLedger 和最近同步状态。", True)

    def counts(self, period, selected, now):
        # Query an existing calendar bucket, then slice it to the exact local range.
        today = now.astimezone().date()
        first, last = _range(today, period)
        needed = (today - first).days + 1
        if self._privacy.max_days and needed > self._privacy.max_days:
            return _reply("查询超出本地 MCP 历史天数限制。", True)
        bucket = next(size for size in (1, 7, 14, 28, 90) if size >= needed)
        data = mail_sensor.dashboard(self._config.data_dir / "mail" / "metadata.sqlite3", bucket, now=now)
        rows = {r["alias"]: r for r in data["accounts"] if r["linked"] and r["alias"] in selected}
        if not rows:
            return _reply("无可用的已绑定邮箱快照，请先在 FocusLedger 同步。", True)
        span = slice(bucket - needed, bucket - (today - last).days)
        accounts = [_summary(row, first, last, row["daily"][span], now) for row in rows.values()]
        report = {"start": first.isoformat(), "end": last.isoformat(), "accounts": accounts,
                  "source": "FocusLedger 本机缓存。缺失或未同步的账号不能按零封计算。"}
        if len(rows) < len(selected):
            report["unavailable_accounts"] = len(selected) - len(rows)
        if all(item["inbox"] is not None for item in accounts) and len(rows) == len(selected):
            report["recorded_total"] = {k: sum(item[k] for item in accounts) for k in ("inbox", "sent")}
        return _reply(json.dumps(report, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=DESCRIPTION)
    parser.add_argument("--account", action="append", required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--read-inbox", action="store_true", help="Allow classic Outlook inbox titles and text")
    parser.add_argument("--original-mail", action="store_true",
                        help="Return original Outlook subjects and plain text, including quoted messages (requires --read-inbox)")
    options = parser.parse_args()
    if options.original_mail and not options.read_inbox:
        parser.error("--original-mail requires --read-inbox")
    os.environ["FOCUSLEDGER_DATA_DIR"] = str(options.data_dir.resolve(strict=True))
    server = MailCountsServer(load_config(), options.account, read_inbox=options.read_inbox,
                              original_mail=options.original_mail)
    server.serve(sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
