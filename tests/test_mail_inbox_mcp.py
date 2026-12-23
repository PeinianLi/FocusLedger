"""Synthetic Outlook and MCP requests only. No live client or mail data needed."""
from contextlib import nullcontext, closing
from dataclasses import replace
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import mail_counts_mcp as bridge, mail_inbox_mcp as inbox
from focusledger.services import mail_reader as mail, mail_sensor, settings


class InboxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = replace(build_default_config(Path(tmp.name)), mcp_audit=False)
        self.db = connect(self.cfg.database_path)
        self.addCleanup(self.db.close)
        apply_migrations(self.db)
        for key in ("analyst", "outlook"):
            settings.set_setting(self.db, "dashboard.mail." + key, "1")
        self.path = self.cfg.data_dir / "mail" / "metadata.sqlite3"
        self.path.parent.mkdir()
        with closing(sqlite3.connect(self.path)) as db, db:
            mail_sensor.initialize(db)
            for alias in ("lab", "other"):
                db.execute("INSERT INTO account_keys VALUES(?,?)", (alias, b"salt"))
                db.execute("INSERT INTO outlook_links VALUES(?,?,NULL)", (alias, "store_" + alias))
        self.row = mail.Header("lab", "inbox", datetime.now(), "Reminder", "Private Person",
                               "store_lab", "private_item", "private_folder")
        self.enterContext(patch.object(inbox.sensors, "outlook_thread", side_effect=nullcontext))
        self.enterContext(patch.object(mail.bridge, "active_session", return_value=object()))
        self.stores = self.enterContext(patch.object(mail.bridge, "stores", return_value=(
            {"store_lab": ("hidden", object()), "store_other": ("other", object())}, 0)))
        self.headers = self.enterContext(patch.object(mail, "headers", return_value=([self.row], "")))
        self.body = self.enterContext(patch.object(mail, "read_text", return_value="Due April 2"))
        self.start(True)

    def start(self, enabled, *, original=False):
        self.s = bridge.MailCountsServer(self.cfg, ["lab"], read_inbox=enabled, original_mail=original)
        self.rpc("initialize", {"protocolVersion": "2025-11-25"})

    def rpc(self, method, params):
        return self.s.handle_message({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def request(self, name="mail_list", **args):
        return self.rpc("tools/call", dict(name=name, arguments=args))

    def data(self, name="mail_list", **args):
        result = self.request(name, **args)["result"]
        self.assertFalse(result["isError"])
        report = json.loads(result["content"][0]["text"])
        envelope = dict(state="ok", content=dict(result=result, verified=False))
        self.assertLessEqual(len(json.dumps(envelope, ensure_ascii=False, separators=(",", ":"))), 3000)
        if "fields" in report:
            report["messages"] = [dict(zip(report["fields"].split(), row.split(" ", 3))) for row in report["messages"]]
        return report

    def ref(self):
        return self.data()["messages"][0]["ref"]

    def read(self, ref, offset=0):
        return self.data("mail_read", refs=[ref], offset=offset)["messages"][0]

    def test_original_subject_and_body_are_returned_without_substitutions(self):
        self.cfg = replace(self.cfg, mcp_blocklist=["lab", "example.org"])
        self.start(True, original=True)
        subject = "Example  Pay Statement / Verification code 123456"
        body = "Test balance: $15.00\r\nlab@example.org https://example.org/inbox?a=1\r\nFrom: demo\n123456789"
        self.headers.return_value = ([replace(self.row, subject=subject)], "")
        self.body.return_value = body
        page = self.data()
        self.assertNotIn("隐藏", page["warning"])
        item = page["messages"][0]
        self.assertEqual(item["subject"], subject)
        self.assertTrue(self.headers.call_args.kwargs["original"])
        self.assertEqual(self.read(item["ref"])["body"], body)
        self.assertTrue(self.body.call_args.kwargs["original"])
        self.assertNotIn(subject, repr(self.s.inbox.refs))
        self.assertNotIn(body, repr(self.s.inbox.refs))
        self.assertEqual(self.s._privacy.level, "full")

    def test_mode_is_process_only_and_tool_notices_are_isolated(self):
        with self.assertRaises(ValueError):
            bridge.MailCountsServer(self.cfg, ["lab"], original_mail=True)
        self.assertIn("error", self.request(original=True))
        self.assertIn("error", self.request("mail_read", refs=[self.ref()], original_mail=True))
        self.start(True, original=True)
        tools = self.rpc("tools/list", {})["result"]["tools"]
        self.assertIn("未脱敏", tools[1]["description"])
        self.assertIn("未经脱敏", tools[2]["description"])
        self.assertTrue(all(t["annotations"]["readOnlyHint"] for t in tools))
        self.start(True)
        normal = self.rpc("tools/list", {})["result"]["tools"]
        self.assertNotIn("未脱敏", normal[1]["description"])
        self.assertIn("部分敏感内容不返回", normal[2]["description"])

    def test_original_mode_does_not_expand_scope(self):
        self.start(True, original=True)
        self.assertIn("error", self.request(account="other"))
        self.assertIn("error", self.request(day="2000-01-01"))
        self.assertIn("error", self.request(folder="sent"))
        self.assertIn("error", self.request("mail_send"))
        ref = self.ref()
        settings.set_setting(self.db, "dashboard.mail.analyst", "0")
        self.assertTrue(self.request("mail_read", refs=[ref])["result"]["isError"])
        self.body.assert_not_called()
        settings.set_setting(self.db, "dashboard.mail.analyst", "1")
        self.assertIn("error", self.read(ref))

    def test_long_original_mail_can_be_reassembled_in_order(self):
        self.start(True, original=True)
        self.body.return_value = ('工单 123456  双空格\r\nFrom: test@example.org\n' * 130) + "end"
        ref = self.ref()
        parts, offset = [], 0
        while offset is not None:
            row = self.read(ref, offset)
            parts.append(row["body"])
            if row["next_offset"] is not None:
                self.assertGreater(row["next_offset"], offset)
            offset = row["next_offset"]
        self.assertEqual("".join(parts), self.body.return_value)

    def test_default_endpoint_stays_counts_only(self):
        self.start(False)
        self.assertEqual([t["name"] for t in self.rpc("tools/list", {})["result"]["tools"]], ["mail_counts"])
        self.assertIn("error", self.request())
        self.assertIn("error", self.request("mail_read", refs=["m12345678"]))
        self.headers.assert_not_called()

    def test_tool_separation_and_reference(self):
        listed = self.data()
        self.body.assert_not_called()
        row = listed["messages"][0]
        self.assertEqual(row["subject"], "Reminder")
        ref = row["ref"]
        self.assertNotIn("Reminder", repr(self.s.inbox.refs))
        msg = self.read(ref)
        self.assertEqual(msg["body"], "Due April 2")
        for forbidden in ("private_item", "private_folder", "store_lab", "Private Person", "store_other"):
            self.assertNotIn(forbidden, str((listed, msg)))
        self.start(True)
        self.assertIn("error", self.read(ref))
        self.body.assert_called_once()

    def test_query_validation(self):
        for args in (dict(account="other"), dict(day="invalid"), dict(day="2000-01-01"),
                     dict(offset=True), dict(folder="sent"), dict(path="secret")):
            self.assertIn("error", self.request(**args))
        for args in (dict(refs=[]), dict(refs=["raw_id"]), dict(refs=[None]), dict(refs="private"),
                     dict(refs=["m12345678"] * 2), dict(refs=["m12345678"], offset=-1)):
            self.assertIn("error", self.request("mail_read", **args))
        self.headers.assert_not_called()
        self.body.assert_not_called()

    def test_revoked_relinked_and_expired(self):
        ref = self.ref()
        settings.set_setting(self.db, "dashboard.mail.analyst", "0")
        self.assertTrue(self.request("mail_read", refs=[ref])["result"]["isError"])
        settings.set_setting(self.db, "dashboard.mail.analyst", "1")
        self.assertIn("error", self.read(ref))
        ref = self.ref()
        with patch.object(inbox.time, "monotonic", return_value=float("inf")):
            self.assertIn("error", self.read(ref))
        ref = self.ref()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE outlook_links SET store_key='new' WHERE account='lab'")
        self.assertIn("error", self.read(ref))
        self.body.assert_not_called()

    def test_protected_and_redacted(self):
        self.headers.return_value = ([replace(self.row, subject="Verification code 4321")], "")
        page = self.data()
        self.assertNotIn("4321", str(page))
        self.assertIn("error", self.read(page["messages"][0]["ref"]))
        self.body.assert_not_called()
        self.headers.return_value = ([self.row], "")
        ref = self.ref()
        self.body.return_value = "安全登录验证码 1234"
        self.assertNotIn("body", self.read(ref))
        self.body.return_value = "card ending in ••••4321\nhttps://example.org/private\nname@example.org\nDue Jan 4, 2027"
        answer = self.read(ref)["body"]
        self.assertIn("Jan 4, 2027", answer)
        for hidden in ("4321", "example.org", "private"):
            self.assertNotIn(hidden, answer)

    def test_large_day_is_bounded_with_no_skipped_items(self):
        self.headers.return_value = ([replace(self.row, subject=str(i) + "中文标题" * 54,
                                              entry=str(i)) for i in range(42)], "")
        collected, offset = [], 0
        while offset is not None:
            page = self.data(offset=offset)
            collected.extend(row["subject"] for row in page["messages"])
            offset = page["next_offset"]
            if offset is not None:
                self.assertEqual(offset, len(collected))
        self.assertEqual(len(set(collected)), 42)

    def test_large_batch_has_quotes_and_continuation(self):
        self.headers.return_value = ([replace(self.row, entry=str(i)) for i in range(8)], "")
        refs = [r["ref"] for r in self.data()["messages"]]
        self.body.return_value = ('Hi \\" friend\n' * 55) + "Apply by January 15, 2027."
        result = self.data("mail_read", refs=refs)
        for row in result["messages"]:
            self.assertIn("January 15", row["excerpt"])
            self.assertEqual(row["next_offset"], len(row["body"]))

    def test_paginated_and_moved(self):
        self.headers.return_value = ([replace(self.row, entry=str(i)) for i in range(42)], "")
        page = self.data()
        self.assertEqual(page["next_offset"], 40)
        self.assertEqual(len(self.data(offset=40)["messages"]), 2)
        ref = page["messages"][0]["ref"]
        self.body.return_value = ("word " * 1300) + "END"
        first = self.read(ref)
        chunks = [first["body"]]
        pos = first["next_offset"]
        self.assertIsNotNone(pos)
        while pos is not None:
            row = self.read(ref, pos)
            chunks.append(row["body"])
            pos = row["next_offset"]
        self.assertEqual("".join(chunks), self.body.return_value)
        self.body.side_effect = ValueError("do not leak store id")
        result = self.read(ref)
        self.assertIn("error", result)
        self.assertNotIn("do not leak", str(result))

    def test_offline_is_not_an_empty_inbox(self):
        self.stores.return_value = ({}, 0)
        page = self.data()
        self.assertNotIn("lab", page["counts"])
        self.assertIn("lab", page["issues"])
        self.headers.assert_not_called()

    def test_foreign_sent_and_old_rows_filtered(self):
        self.headers.return_value = ([self.row, replace(self.row, direction="sent"),
                                      replace(self.row, alias="other"),
                                      replace(self.row, at=self.row.at - timedelta(days=1))], "")
        self.assertEqual(self.data()["counts"], {"lab": 1})
