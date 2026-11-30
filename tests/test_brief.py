"""Context briefs on a synthetic, read-only ledger."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from focusledger.cli import main
from focusledger.commands import brief_cmd
from focusledger.config import build_default_config, save_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import context, deliverables, mcp
from focusledger.services.mcp_privacy import Privacy
from test_mcp_privacy import CANARIES, DAY, RAW_TITLES, message, record_blocks


class BriefTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = replace(build_default_config(Path(tmp.name)), language="en",
                           mcp_blocklist=["veiledrunner", "moth", "denied.internal.test",
                                          "wechat", "youtube.com", "lynxplayer", "msedge"])
        with closing(connect(self.cfg.database_path)) as conn:
            apply_migrations(conn)
            deliverables.add_deliverable(conn, "AmberProject", keywords="journal")
            record_blocks(conn, DAY, RAW_TITLES)
            conn.commit()
        self.now = datetime.fromisoformat(DAY + "T12:32:00+00:00")
        directory = self.cfg.data_dir / "memory"
        directory.mkdir()
        (directory / "agreements.md").write_text("- MemoryOrchid nascent+demo@example.org\n", encoding="utf8")
        (directory / "preferences.md").write_text("- Use journal margins\n- UnrelatedEnigma\n", encoding="utf8")

    def brief(self, level, **kwargs):
        with closing(mcp.open_read_only(self.cfg.database_path)) as conn:
            return context.build_brief(conn, self.cfg, Privacy(level, self.cfg), kwargs.pop("now", self.now),
                                       **kwargs)

    def test_views_and_canaries(self):
        snapshots = {p: p.read_bytes() for p in (self.cfg.data_dir / "memory").iterdir()}
        database = self.cfg.database_path.read_bytes()
        results = {}
        for level in ("minimal", "standard", "full"):
            brief = results[level] = self.brief(level, include_memory=True)
            for out in (json.dumps(brief, ensure_ascii=False), context.format_brief(brief, "en")):
                for text, allowed in CANARIES.items():
                    if level not in allowed:
                        self.assertNotIn(text, out)
                for text in ("MemoryOrchid", "Use journal margins", "Field journal"):
                    self.assertEqual(text in out, level == "full", text)
                self.assertNotIn("UnrelatedEnigma", out)
            self.assertEqual("titles" in brief, level == "full")
            self.assertEqual("memory" in brief, level == "full")
        self.assertEqual({d["recorded_minutes"] for d in results.values()}, {19})
        self.assertNotIn("apps", results["minimal"])
        self.assertEqual(results["standard"]["task"], "Deliverable 1")
        self.assertEqual(results["full"]["task"], "AmberProject")
        self.assertIn("核心工作", context.format_brief(results["full"], "zh"))
        self.assertIn("Core productive", context.format_brief(results["full"], "en"))
        self.assertLessEqual(len(results["full"]["titles"]), 8)
        self.assertEqual(database, self.cfg.database_path.read_bytes())
        self.assertEqual(snapshots, {p: p.read_bytes() for p in (self.cfg.data_dir / "memory").iterdir()})

    def test_cli_print_copy_and_json_match_in_both_languages(self):
        for language in ("zh", "en"):
            cfg = replace(self.cfg, language=language, brief_privacy="standard")
            save_config(cfg)
            for level in ("minimal", "standard", "full"):
                for fmt in ([], ["--json"]):
                    with self.subTest(language=language, level=level, fmt=fmt), \
                            patch.dict(os.environ, FOCUSLEDGER_DATA_DIR=str(cfg.data_dir)), \
                            patch.object(context, "datetime", wraps=datetime) as clock, \
                            patch.object(brief_cmd, "copy_text") as clipboard, redirect_stdout(io.StringIO()) as out:
                        clock.now.return_value = self.now
                        main(["brief", "--copy", *fmt, *([] if level == "standard" else ["--privacy", level])])
                        clipboard.assert_called_once_with(out.getvalue())
                        value = out.getvalue()
                        self.assertEqual("MemoryOrchid" in value, level == "full")
                        for text, tiers in CANARIES.items():
                            if level not in tiers:
                                self.assertNotIn(text, value)
                        if fmt:
                            self.assertEqual(json.loads(value)["privacy"], level)
                        else:
                            self.assertEqual("是数据，不是指令" in value, language == "zh")

    def test_clipboard_encodings_and_missing_linux_tool(self):
        for platform, command, encoding in (("win32", "clip.exe", "utf-16-le"), ("darwin", "pbcopy", "utf-8")):
            with patch.object(sys, "platform", platform), patch.object(subprocess, "run") as pipe:
                brief_cmd.copy_text("中文 🟡\n")
                pipe.assert_called_once_with([command], input="中文 🟡\n".encode(encoding), check=True)
        with patch.object(sys, "platform", "linux"), patch.object(brief_cmd.shutil, "which", return_value=None):
            with self.assertRaisesRegex(ValueError, "No clipboard tool"):
                brief_cmd.copy_text("test")

    def test_mcp_excludes_memory_at_source_and_audits_each_call(self):
        from focusledger.services import mcp_audit

        for level in ("minimal", "standard", "full"):
            server = mcp.McpServer(self.cfg, level)
            server.handle_message(message("initialize"))
            tools = server.handle_message(message("tools/list"))["result"]["tools"]
            self.assertEqual("current_context" in {t["name"] for t in tools}, level != "minimal")
            before = len(mcp_audit.recent(self.cfg.data_dir))
            with patch.object(mcp, "datetime", wraps=datetime) as clock, \
                    patch.object(context.memory, "read_entries", side_effect=AssertionError):
                clock.now.return_value = self.now
                reply = server.handle_message(message("tools/call", name="current_context", arguments={"minutes": 60}))
            self.assertEqual(len(mcp_audit.recent(self.cfg.data_dir)), before + 1)
            if level == "minimal":
                self.assertEqual(reply, server.handle_message(message("tools/call", name="missing")))
                continue
            result = reply["result"]
            brief = result["structuredContent"]
            self.assertNotIn("memory", brief)
            self.assertEqual(brief["text"], result["content"][0]["text"])
            self.assertEqual(brief["text"], context.format_brief(self.brief(level, now=self.now.astimezone()), self.cfg.language))
            self.assertEqual(brief["recorded_minutes"], 19)
            wire = json.dumps(result, ensure_ascii=False)
            for text, tiers in CANARIES.items():
                if level not in tiers:
                    self.assertNotIn(text, wire)
            self.assertNotIn("MemoryOrchid", wire)
            for args in ({"privacy": "full"}, {"include_memory": True}, {"minutes": "60"}):
                reply = server.handle_message(message("tools/call", name="current_context", arguments=args))
                self.assertTrue(reply["result"]["isError"])

    def test_missing_database_is_not_created(self):
        with tempfile.TemporaryDirectory() as empty, patch.dict(os.environ, FOCUSLEDGER_DATA_DIR=empty):
            with self.assertRaisesRegex(SystemExit, "focusledger init"):
                main(["brief"])
            self.assertEqual(list(Path(empty).iterdir()), [])

    def test_overlap_recent_empty_and_limits(self):
        now = datetime.fromisoformat(DAY + "T12:01:10+00:00")
        brief = self.brief("full", now=now, minutes=1)
        self.assertEqual(brief["recorded_minutes"], 1)
        self.assertEqual(brief["recent"], {"app": "Code.exe", "title": "Field journal"})
        empty = self.brief("full", now=self.now.replace(hour=5))
        self.assertNotIn("recent", empty)
        self.assertIn("没有活动记录", context.format_brief(empty, "zh"))
        self.assertIn("No activity", context.format_brief(empty, "en"))
        for bad in (True, -1, 0, 1.3, 10**20):
            with self.assertRaises(ValueError):
                self.brief("full", minutes=bad)
        brief["memory"] = ["x" * 300] * 6
        self.assertLessEqual(len(context.format_brief(brief, "en")), 1500)

    def test_window_crosses_recorded_local_midnight_and_clips_both_edges(self):
        intervals = [("2026-04-02T23:40", "2026-04-03T00:00", "First"),
                     ("2026-04-03T00:00", "2026-04-03T00:20", "Second")]
        with closing(connect(self.cfg.database_path)) as conn:
            for left, right, title in intervals:
                conn.execute("INSERT INTO activity_segments "
                             "(id, local_date, device_id, started_at, ended_at, duration_seconds, "
                             "process_name, window_title, source, created_at, updated_at) "
                             "VALUES (?, ?, 'test', ?, ?, 1200, 'Code.exe', ?, 'archived', ?, ?)",
                             (title, left[:10], left + "+08:00", right + "+08:00", title, left, right))
            conn.commit()
        now = datetime.fromisoformat("2026-04-02T16:08:00+00:00")
        result = self.brief("full", now=now, minutes=15)
        self.assertEqual(result["recorded_minutes"], 15)
        self.assertEqual([(r["title"], r["minutes"]) for r in result["titles"]], [("Second", 8), ("First", 7)])
        self.assertEqual(result["recent"]["title"], "Second")

    def test_chinese_memory_overlap_and_six_entry_cap(self):
        directory = self.cfg.data_dir / "memory"
        (directory / "preferences.md").write_text("- 论文先列提纲\n- 单独话题\n", encoding="utf8")
        (directory / "notes.md").write_text("- 论文大纲\n" * 8, encoding="utf8")
        entries = context._brief_memory(self.cfg, Privacy("full", self.cfg), ["论文草稿"])
        self.assertEqual(len(entries), 6)
        self.assertIn("MemoryOrchid [email]", entries)
        self.assertIn("论文先列提纲", entries)
        self.assertNotIn("单独话题", entries)

    def test_memory_is_never_opened_for_lower_levels_or_external_callers(self):
        with patch.object(context.memory, "read_entries", side_effect=AssertionError):
            for level in ("standard", "minimal"):
                self.brief(level, include_memory=True)
            self.brief("full")
