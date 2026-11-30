"""Disclosure and auditing at the external MCP boundary."""
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone

from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import analyst, deliverables
from focusledger.services.activity import record_activity_snapshot
from focusledger.models import ActiveWindowSnapshot
from focusledger.cli import build_parser
from focusledger.config import build_default_config, load_config
from focusledger.services import mcp, mcp_audit


def message(method, **params):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


class CommandTests(unittest.TestCase):
    def run_cmd(self, *argv):
        args = build_parser().parse_args(["mcp", *argv])
        printed = io.StringIO()
        with redirect_stdout(printed):
            args.func(args)
        return printed.getvalue()

    def test_blocklist_commands_and_audit_log(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"FOCUSLEDGER_DATA_DIR": tmp}):
            self.run_cmd("block", "add", "MixedName")
            self.run_cmd("block", "add", "mixedname")
            self.assertEqual(self.run_cmd("block", "list").splitlines(), ["MixedName"])
            self.assertEqual(load_config().mcp_blocklist, ["MixedName"])
            self.run_cmd("block", "remove", "MIXEDNAME")
            self.assertEqual(load_config().mcp_blocklist, [])
            for level, count in (("minimal", 5), ("standard", 9), ("full", 9)):
                self.assertEqual(len(self.run_cmd("tools", "--privacy", level).splitlines()), count * 2)
            for command in ("serve", "config", "tools"):
                with self.assertRaisesRegex(SystemExit, "conflicts"):
                    self.run_cmd(command, "--include-titles", "--privacy", "minimal")
            server = mcp.McpServer(load_config())
            server.handle_message(message("initialize"))
            for name in ("list_days", "missing"):
                server.handle_message(message("tools/call", name=name))
            self.assertEqual(json.loads(self.run_cmd("log", "--json", "--limit", "1"))[0]["tool"], "missing")
            self.assertEqual(len(self.run_cmd("log").splitlines()), 2)


class AuditTests(unittest.TestCase):
    def test_fail_closed_rotation_and_protocol_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cfg = build_default_config(root)
            server = mcp.McpServer(cfg, "minimal")
            server.handle_message(message("initialize", protocolVersion="2025-11-25",
                                          clientInfo={"name": "synthetic", "version": "1"}))
            call = message("tools/call", name="timeline", arguments={"privacy": "full"})
            with patch.object(mcp_audit, "MAX_BYTES", 1):
                for _ in range(3):
                    reply = server.handle_message(call)
                    self.assertEqual(reply["error"]["code"], mcp.INVALID_PARAMS)
            records = mcp_audit.recent(root)
            self.assertEqual(len(records), 2)
            self.assertEqual(records[-1]["client_name"], "synthetic")
            self.assertEqual(records[-1]["client_version"], "1")
            self.assertEqual(records[-1]["privacy"], "minimal")
            self.assertEqual(records[-1]["arguments"], {"privacy": "full"})
            self.assertEqual(records[-1]["response_bytes"], len(mcp._encode(reply)) + 1)
            self.assertTrue(records[-1]["error"])
            self.assertNotIn("Unknown tool", json.dumps(records))
            log = root / mcp_audit.FILENAME
            log.chmod(0o444)
            try:
                denied = server.handle_message(message("tools/call", name="list_days"))["result"]
                self.assertTrue(denied["isError"])
                self.assertIn("check permissions", denied["content"][0]["text"].lower())
                self.assertNotIn("structuredContent", denied)
            finally:
                log.chmod(0o600)
            log.unlink()
            log.mkdir()
            denied = server.handle_message(message("tools/call", name="list_days"))["result"]
            self.assertTrue(denied["isError"])
            self.assertIn("mcp_audit", denied["content"][0]["text"])
            self.assertNotIn("structuredContent", denied)
            fresh = mcp.McpServer(replace(cfg, mcp_audit=False))
            fresh.handle_message(message("initialize"))
            self.assertIn("focusledger init", fresh.handle_message(
                message("tools/call", name="list_days"))["result"]["content"][0]["text"])

    def test_request_metadata_does_not_borrow_another_clients_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            server = mcp.McpServer(build_default_config(root))
            server.handle_message(message("initialize", clientInfo={"name": "legacy", "version": "0"}))
            meta = {"io.modelcontextprotocol/protocolVersion": mcp.MODERN_VERSIONS[0],
                    "io.modelcontextprotocol/clientCapabilities": {}}
            for extra in ({"io.modelcontextprotocol/clientInfo": {"name": "modern", "version": "2"}}, {}):
                server.handle_message(message("tools/call", name="list_days", _meta={**meta, **extra}))
            self.assertEqual([r["client_name"] for r in mcp_audit.recent(root)], ["modern", ""])


OLD = "2025-12-01"
DAY = "2026-03-13"
LAST = "2026-03-19"
# Exact observable strings. Each set names the tiers allowed to disclose it.
CANARIES = {
    "RavenNotes.exe": {"full"}, "vault.unusual.test": {"full"},
    "Code.exe": {"standard", "full"}, "github.com": {"standard", "full"},
    "Field journal": {"full"}, "nascent+demo@example.org": set(),
    "quokka-path": set(), "PrivateOwner": set(), "4321-6789-1234-5678": set(),
    "sk-K3cHUAxy9VU3W8Dm6Qws": set(), "IndigoPause": {"full"},
    "AmberProject": {"full"}, "JuniperTask": {"full"},
    "VeiledRunner.exe": set(), "MOTH packet": set(), "OldVaultMarker": set(),
    "denied.internal.test": set(), "queryCanary": set(),
    "李老师": set(), "Funny cats compilation": set(), "Episode 12 - private show": set(),
    "youtube.com": set(), "burrow.private.test": set(), "stackoverflow.com": set(),
}
RAW_TITLES = [
    ("Code.exe", "Field journal"),
    ("RavenNotes.exe", "Contact nascent+demo@example.org"),
    ("chrome.exe", "vault.unusual.test - Google Chrome"),
    ("Code.exe", "Visit https://public.example/quokka-path?queryCanary=yes#here"),
    ("Probe.exe", r"Open C:\Users\PrivateOwner\folder\draft.txt"),
    ("Code.exe", "Card 4321-6789-1234-5678"),
    ("Probe.exe", "Key sk-K3cHUAxy9VU3W8Dm6Qws"),
    ("VeiledRunner.exe", "MOTH packet"),
    ("chrome.exe", "denied.internal.test - Google Chrome"),
    ("Code.exe", "Visible closing stretch"),
    ("chrome.exe", "GitHub - Google Chrome"),
    ("WeChat.exe", "李老师"),
    ("chrome.exe", "Funny cats compilation - YouTube - Google Chrome"),
    ("LynxPlayer.exe", "Episode 12 - private show"),
    ("msedge.exe", "burrow.private.test - Microsoft Edge"),
    ("firefox.exe", "MOTH - Stack Overflow"),
]


def record_blocks(conn, day, blocks):
    start = datetime.fromisoformat(day).replace(hour=12, tzinfo=timezone.utc)
    for i, (app, title) in enumerate(blocks):
        for j in range(8):
            snapshot = ActiveWindowSnapshot(captured_at=start + timedelta(minutes=2*i, seconds=10*j),
                                            process_id=1, process_name=app, executable_path="C:/PrivateOwner/bin/" + app,
                                            window_title=title, window_handle="1")
            record_activity_snapshot(conn, device_id="test", snapshot=snapshot, segment_gap_seconds=15, idle_seconds=0)


class DisclosureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = replace(build_default_config(Path(tmp.name)), mcp_max_days=2,
                           mcp_blocklist=["veiledrunner", "moth", "DENIED.internal.test",
                                          "wechat", "youtube.com", "lynxplayer", "msedge"])
        with closing(connect(self.cfg.database_path)) as conn:
            apply_migrations(conn)
            record_blocks(conn, OLD, [("OldVaultMarker.exe", "OldVaultMarker")])
            record_blocks(conn, DAY, RAW_TITLES)
            record_blocks(conn, LAST, [("Code.exe", "Final day")])
            start = DAY + "T12:00:00+00:00"
            conn.execute("INSERT INTO time_annotations(id,local_date,started_at_utc,ended_at_utc,label,created_at) "
                         "VALUES(?,?,?,?,?,?)", ("label", DAY, start, DAY+"T12:00:12+00:00", "IndigoPause", start))
            goal = deliverables.add_deliverable(conn, "AmberProject nascent+demo@example.org")
            deliverables.add_task(conn, "JuniperTask 4321-6789-1234-5678", goal["id"])
            deliverables.add_task(conn, "MOTH packet", goal["id"])
            conn.commit()

    def test_requests_cannot_change_the_level_or_source_path(self):
        server = mcp.McpServer(self.cfg, "standard")
        init = message("initialize", privacy="full", include_titles=True)
        server.handle_message(init)
        base = server.handle_message(message("tools/call", name="timeline", arguments={"date": DAY, "min_minutes": 0}))
        altered = message("tools/call", name="timeline", privacy="full",
                          arguments={"date": DAY, "min_minutes": 0, "privacy": "full", "include_titles": True},
                          _meta={"privacy": "full"})
        altered["privacy"] = "full"
        self.assertEqual(mcp._encode(base), mcp._encode(server.handle_message(altered)))
        for level, expected in (("minimal", "(other app)"), ("standard", "(other app)"), ("full", "Code.exe")):
            policy = mcp.Privacy(level, self.cfg)
            self.assertEqual(policy.name("process_name", "C:/PrivateOwner/Code.exe"), expected)
            self.assertEqual(policy.name("process_name", "my-secret-notes.exe"),
                             "my-secret-notes.exe" if level == "full" else "(other app)")

    def test_timeline_chooses_the_longest_eligible_title_and_keeps_all_time(self):
        day = "2026-12-01"
        hidden = "Funny cats compilation - YouTube - Google Chrome"
        public = "Public research"
        with closing(connect(self.cfg.database_path)) as conn:
            record_blocks(conn, day, [("chrome.exe", hidden), ("chrome.exe", hidden),
                                      ("chrome.exe", public), ("WeChat.exe", "李老师"),
                                      ("chrome.exe", hidden)])
            # Away annotations can remove the inferred site from classification.
            start = day + "T12:08:00+00:00"
            conn.execute("INSERT INTO time_annotations(id,local_date,started_at_utc,ended_at_utc,label,created_at) "
                         "VALUES(?,?,?,?,?,?)", ("away", day, start, day + "T12:10:00+00:00", "away", start))
            conn.commit()
            args = {"date": day, "min_minutes": 0}
            local = analyst.tool_timeline(analyst.Ledger(conn, self.cfg), args)["blocks"]
        self.assertEqual([b["main_title"] for b in local], [hidden, "李老师", hidden])
        server = mcp.McpServer(self.cfg, "full")
        server.handle_message(message("initialize"))
        reply = server.handle_message(message("tools/call", name="timeline", arguments=args))
        blocks = reply["result"]["structuredContent"]["blocks"]
        self.assertEqual(blocks[0]["main_title"], public)
        for block in blocks[1:]:
            self.assertNotIn("main_title", block)
        for internal, external in zip(local, blocks, strict=True):
            for field in ("start", "end", "minutes", "effective_pct", "category"):
                self.assertEqual(internal[field], external[field])

    def test_standard_names_only_exact_builtin_apps_and_browsers(self):
        day = "2026-12-01"
        known = ["chrome.exe", "msedge.exe", "firefox.exe", "WeChat.exe", "Notion.APP"]
        private = ["my-secret-notes.exe", "notes-private.exe", "xnotion.exe", "notes.exe.app"]
        blocked = "Zotero.exe"
        apps = known + private + [blocked]
        cfg = replace(self.cfg, mcp_blocklist=["zOtErO"])
        with closing(connect(cfg.database_path)) as conn:
            record_blocks(conn, day, [(app, "Window") for app in apps])
            conn.commit()
        for level in ("minimal", "standard", "full"):
            with self.subTest(level=level):
                server = mcp.McpServer(cfg, level)
                server.handle_message(message("initialize"))
                def call(name, **args):
                    return server.handle_message(message("tools/call", name=name, arguments=args))
                summary = call("day_summary", date=day)["result"]["structuredContent"]
                if level == "minimal":
                    self.assertNotIn("top_apps", summary)
                    self.assertNotIn("timeline", [t.name for t in mcp.read_tools(level)])
                    for app in apps:
                        self.assertNotIn(app, json.dumps(summary))
                    continue
                timeline = call("timeline", date=day, min_minutes=0)["result"]["structuredContent"]
                visible = known if level == "standard" else known + private
                expected = [app if app in visible else analyst.OTHER_APP for app in apps]
                self.assertEqual([b["app"] for b in timeline["blocks"]], expected)
                for app in apps:
                    result = call("app_usage", query=app, start=day, end=day)["result"]["structuredContent"]
                    self.assertEqual([row["name"] for row in result["matches"]], [app] if app in visible else [])

    def test_unlimited_window_and_stable_aliases(self):
        cfg = replace(self.cfg, mcp_max_days=0)
        server = mcp.McpServer(cfg)
        server.handle_message(message("initialize"))
        def tool(name):
            return server.handle_message(message("tools/call", name=name))["result"]["structuredContent"]
        self.assertEqual(tool("list_days")["raw_dates"], [OLD, DAY, LAST])
        self.assertEqual(tool("deliverables")["deliverables"][0]["title"], "Deliverable 1")
        with closing(connect(cfg.database_path)) as conn:
            new = deliverables.add_deliverable(conn, "Brand new", priority=1)
            for index in range(10):
                deliverables.add_task(conn, f"Task {index}", new["id"])
        records = tool("deliverables")["deliverables"]
        self.assertEqual([(r["title"], r["open_task_count"]) for r in records],
                         [("Deliverable 2", 10), ("Deliverable 1", 2)])

    def test_each_tiers_wire_output_and_totals(self):
        totals = []
        for level in ("minimal", "standard", "full"):
            with self.subTest(level=level):
                raw = []
                server = mcp.McpServer(self.cfg, level)
                def send(method, **params):
                    req = message(method, **params)
                    reply = server.handle_message(req)
                    raw.append(mcp._encode(reply))
                    return reply
                def call(tool, **args):
                    return send("tools/call", name=tool, arguments=args)
                send("initialize", protocolVersion="2025-11-25")
                send("server/discover")
                available = [t["name"] for t in send("tools/list")["result"]["tools"]]
                self.assertEqual(available, [t.name for t in mcp.read_tools(level)])
                index = call("list_days")["result"]["structuredContent"]
                self.assertEqual((index["first_date"], index["last_date"], index["raw_dates"],
                                  index["attention_tracked_from"]), (DAY, LAST, [DAY, LAST], DAY))
                blocks = []
                for day in (OLD, DAY, LAST, "2026-02-01"):
                    res = call("day_summary", date=day)["result"]
                    if day not in (DAY, LAST):
                        self.assertTrue(res["isError"])
                    elif day == DAY:
                        summary = res["structuredContent"]
                        totals.append((summary["recorded_hours"], summary["effective_hours"], summary["categories"]))
                        self.assertEqual("marked_absent" in summary, level != "minimal")
                        if level != "minimal":
                            self.assertEqual("label" in summary["marked_absent"][0], level == "full")
                    if "timeline" in available:
                        reply = call("timeline", date=day, min_minutes=0, privacy="full", include_titles=True)["result"]
                        blocks.extend(reply.get("structuredContent", {}).get("blocks", []))
                if level == "full":
                    titles = [b["main_title"] for b in blocks if "main_title" in b]
                    for cleaned in ("Contact [email]", "Visit https://public.example", "Open draft.txt",
                                    "Card [number]", "Key [token]"):
                        self.assertIn(cleaned, titles)
                for start, end in ((OLD, OLD), (OLD, LAST), (DAY, LAST), (LAST, LAST)):
                    for tool in ("range_summary", "hourly_profile"):
                        call(tool, start=start, end=end)
                    call("compare_ranges", a_start=start, a_end=end, b_start=LAST, b_end=LAST)
                    if "deliverables" in available:
                        result = call("deliverables", start=start, end=end)["result"]["structuredContent"]
                        g = result["deliverables"][0]
                        if level == "standard":
                            self.assertEqual((g["title"], g["open_task_count"]), ("Deliverable 1", 2))
                            self.assertNotIn("open_tasks", g)
                        else:
                            self.assertEqual(g["title"], "AmberProject [email]")
                            self.assertCountEqual(g["open_tasks"], ["JuniperTask [number]", "[withheld]"])
                no_match = call("app_usage", query="NeverPresent") if "app_usage" in available else None
                for text, visible in CANARIES.items():
                    result = call("app_usage", query=text)
                    if level == "minimal":
                        absent = call("unknown")
                        self.assertEqual(result["error"]["code"], mcp.INVALID_PARAMS)
                        self.assertEqual(mcp._encode(result), mcp._encode(absent))
                    elif text not in ("Code.exe", "github.com", "RavenNotes.exe", "vault.unusual.test") or level not in visible:
                        self.assertEqual(mcp._encode(result), mcp._encode(no_match))
                for name in ("timeline", "deliverables"):
                    if name not in available:
                        self.assertEqual(mcp._encode(call(name)), mcp._encode(call("unknown")))
                # Decode the ASCII wire escapes so non-ASCII titles are checked too.
                joined = "\n".join(json.dumps(json.loads(line), ensure_ascii=False) for line in raw).casefold()
                for text, visible in CANARIES.items():
                    self.assertEqual(text.casefold() in joined, level in visible, text)
        self.assertEqual(totals[0], totals[1])
        self.assertEqual(totals[0], totals[2])
