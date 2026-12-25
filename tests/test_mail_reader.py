"""Synthetic-only regression coverage for the dashboard's on-demand, isolated mail path."""

from contextlib import nullcontext, closing
from dataclasses import replace
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.server.analyst_jobs import AnalystJobs
from focusledger.services import mail_sensor, mail_reader as mr, settings, analyst, conversations


class MailReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = replace(build_default_config(Path(tmp.name)), llm_enabled=True)
        self.db = connect(self.cfg.database_path)
        self.addCleanup(self.db.close)
        apply_migrations(self.db)
        path = self.cfg.data_dir / "mail" / "metadata.sqlite3"
        path.parent.mkdir(exist_ok=True)
        with closing(connect(path)) as db, db:
            mail_sensor.initialize(db)
            db.execute("INSERT INTO account_keys VALUES('lab',?)", (b"synthetic",))
            db.execute("INSERT INTO outlook_links VALUES('lab','store',NULL)")
        self.row = mr.Header(
            "lab",
            "inbox",
            datetime.now() - timedelta(days=1),
            "Summer access",
            "Avery",
            "store",
            "short-secret",
            "folder",
        )
        self.item = SimpleNamespace(
            Parent=SimpleNamespace(StoreID="store", EntryID="folder"),
            EntryID="long-secret",
            MessageClass="IPM.Note",
            UnRead=True,
            Body="Go to North Gate. https://example.org/a lab@example.org\nFrom: old",
        )
        self.session = MagicMock()
        self.session.GetItemFromID.return_value = self.item
        self.session.CompareEntryIDs.return_value = True
        self.active = {"store": ("lab", SimpleNamespace(StoreID="store"))}
        self.mock(mr.sensors, "outlook_thread", nullcontext())
        self.provider = self.mock(mr.bridge, "active_session", self.session)
        self.mock(mr.bridge, "stores", (self.active, 0))
        self.mock(mr.llm, "installed_models", ("test",))
        self.mock(mr.llm, "model_capabilities", ())
        self.chat = self.mock(mr.llm, "chat", {"message": {"content": "fixture [1]"}})

    def mock(self, obj, field, result):
        provider = patch.object(obj, field, return_value=result)
        self.addCleanup(provider.stop)
        return provider.start()

    def allow(self):
        for name in ("outlook", "analyst"):
            settings.set_setting(self.db, "dashboard.mail." + name, "1")

    def test_attention_requests_and_explicit_header_limit(self):
        self.assertTrue(mr.parse("我最近收到了哪些邮件，有什么要注意的吗", ["lab"]).bodies)
        self.assertFalse(mr.parse("我最近收到了哪些邮件", ["lab"]).bodies)
        self.assertFalse(mr.parse("只看标题，有什么邮件需要注意？", ["lab"]).bodies)
        self.assertFalse(mr.parse("总结今天的邮件，不要读正文", ["lab"]).bodies)

    def test_routing_and_dates(self):
        self.assertTrue(mr.wants_mail("昨天有什么邮件吗"))
        self.assertFalse(mr.wants_mail("邮箱应用用了多久"))
        query = mr.parse("昨天 gmail2 邮箱有什么？", ["gmail", "gmail2"], date(2030, 1, 1))
        self.assertEqual(query.aliases, ("gmail2",))
        self.assertEqual(query.start, date(2029, 12, 31))
        self.assertFalse(query.bodies)
        q = mr.parse("我与 Avery 的邮件往来", ["lab"])
        self.assertTrue(q.bodies and q.related)
        self.assertEqual(q.directions, ("inbox", "sent"))
        self.assertEqual(mr.parse("已发送邮件", ["lab"]).directions, ("sent",))
        with self.assertRaises(ValueError):
            mr.parse("邮箱账号:unknown", ["lab"])

    def test_permission_gates_and_cache(self):
        for name in ("outlook", "analyst"):
            self.assertEqual(mr.answer(self.db, self.cfg, "昨天有哪些邮件", "test")[0]["mode"], "cached")
            settings.set_setting(self.db, "dashboard.mail." + name, "1")
        settings.set_setting(self.db, "dashboard.mail.history", "0")
        self.assertIn("已关闭", mr.answer(self.db, self.cfg, "邮件", "test")[0]["answer"])
        self.provider.assert_not_called()
        self.chat.assert_not_called()

    def test_read_only(self):
        self.allow()
        self.assertIn("只能查阅", mr.answer(self.db, self.cfg, "帮我发送邮件", "test")[0]["answer"])
        self.provider.assert_not_called()

    def test_sibling_and_different_account(self):
        other = replace(self.row, alias="office", person="Desk")
        sibling = replace(self.row, person="Desk", subject="Re: Summer access")
        query = mr.parse("Avery 邮件往来", ["office", "lab"])
        self.assertEqual(mr.matches([other, sibling, self.row], query), [sibling, self.row])

    def test_references_cannot_cross_seasons(self):
        query = mr.parse("Avery 邮件往来", ["lab"])
        row = replace(self.row, subject="Summer 2030 access")
        old = replace(row, subject="Winter 2029 access tasks", person="list", at=row.at - timedelta(days=7))
        related = replace(old, subject="Summer 2030 access tasks")
        primary = {
            row: 'As mentioned previously, see "Returning visitors" for access tasks and workshop details.'
        }
        with patch.object(
            mr,
            "read_text",
            return_value="Avery. Returning visitors access tasks and workshop details. June 20 is the deadline.",
        ) as read:
            found = mr.expand(None, {}, query, [row, old, related], [row], primary)
        self.assertEqual(found, [related])
        self.assertNotIn("June 20", primary[related])
        self.assertEqual(read.call_count, 1)

    def test_schedule_and_unknown_alias(self):
        with self.assertRaises(ValueError):
            mr.parse("昨天gmail3邮箱", ["gmail", "gmail2"])
        self.item.Body = "June 25, 2030 - Morning class\r\nJune 26, 2030 - Afternoon class"
        text = mr.read_text(self.session, self.active, self.row, 500)
        self.assertEqual(
            mr.schedule_rows(text),
            [
                {"date": "June 25, 2030", "event": "Morning class"},
                {"date": "June 26, 2030", "event": "Afternoon class"},
            ],
        )
        self.assertNotIn("June 26", mr.schedule_rows(text)[0]["event"])
        q = mr.parse("主题为“Summer access later”的邮件", ["lab"])
        self.assertFalse(mr.matches([self.row], q))

    def test_only_sent_dates_are_not_confirmations(self):
        records = [
            dict(
                id=1, direction="sent", related=False, text="Is June 2 the deadline? I can also do July 9."
            ),
            dict(id=2, direction="inbox", related=False, text="July 9, 2030 is open. Expect 3-9 hours."),
            dict(id=3, direction="inbox", related=True, text="June 2 was the deadline last year."),
        ]
        self.assertEqual(mr.qualify_sent_dates(records), ["June 2 [1]"])
        self.assertNotIn("June 2", records[0]["text"])
        self.assertIn("July 9", records[0]["text"])
        self.assertIn("3-9 hours", records[1]["text"])
        self.assertIn("June 2", records[-1]["text"])

    def test_source_numbers_are_verbatim(self):
        text = "Try LAB 493. Read item 3. Ready in 6-8 hours.\nThanks."
        self.assertEqual(mr.reference_lines(text), ["Try LAB 493.", "Read item 3.", "Ready in 6-8 hours."])

        numbered = "See the 2nd and 5th bullet points. The 3rd item concerns training."
        self.assertEqual(" ".join(mr.reference_lines(numbered)), numbered)

    def test_original_mode_preserves_plaintext_after_verifying_item(self):
        self.item.Body = "Full  body\r\nhttps://example.org/a  office@example.org\r\nFrom: old\r\n123456789"
        self.assertEqual(mr.read_text(self.session, self.active, self.row, 500, original=True), self.item.Body)
        self.assertNotIn("example.org", mr.read_text(self.session, self.active, self.row, 500))
        self.session.CompareEntryIDs.return_value = False
        with self.assertRaises(ValueError):
            mr.read_text(self.session, self.active, self.row, 500, original=True)
        self.session.CompareEntryIDs.return_value = True
        self.item.Parent.StoreID = "other"
        with self.assertRaises(ValueError):
            mr.read_text(self.session, self.active, self.row, 500, original=True)
        self.assertTrue(self.item.UnRead)

    def test_exact_item_and_redaction(self):
        text = mr.read_text(self.session, self.active, self.row, 500)
        self.assertIn("North Gate", text)
        for part in ("old", "example.org", "https"):
            self.assertNotIn(part, text)
        self.assertTrue(self.item.UnRead)
        self.session.CompareEntryIDs.return_value = False
        with self.assertRaises(ValueError):
            mr.read_text(self.session, self.active, self.row, 500)
        self.item.Parent.StoreID = "other"
        self.session.CompareEntryIDs.return_value = True
        with self.assertRaises(ValueError):
            mr.read_text(self.session, self.active, self.row, 500)

    def test_untrusted_tool_output_and_no_remote(self):
        self.allow()
        for cfg, model in [
            (replace(self.cfg, llm_base_url="https://example.org"), "test"),
            (self.cfg, "missing"),
        ]:
            with self.assertRaises(mr.llm.LlmUnavailable):
                mr.summarize(cfg, model, "question", [])
        self.chat.assert_not_called()
        self.chat.return_value = {"message": {"content": "sent", "tool_calls": [{"name": "send"}]}}
        result, _ = mr.answer(self.db, self.cfg, "读信", "test", self.row)
        self.assertIn("暂时无法", result["answer"])
        self.assertNotIn("tools", self.chat.call_args.kwargs)
        self.assertIn("North Gate", result["excerpt"])

    def test_no_results_and_changed_binding(self):
        self.allow()
        with patch.object(mr, "headers", return_value=([self.row], "")):
            result, refs = mr.answer(self.db, self.cfg, "昨天主题为“nonexistent”的邮件", "test")
        self.assertIn("匹配 0", result["answer"])
        self.assertEqual(refs, [])
        result, _ = mr.answer(self.db, self.cfg, "读信", "test", replace(self.row, store_key="gone"))
        self.assertIn("绑定已变化", result["answer"])
        self.chat.assert_not_called()

    def test_analyst_jobs_and_expiry(self):
        self.allow()
        now = 0.0
        jobs = AnalystJobs(self.cfg, clock=lambda: now)

        def ask(*args, **kwargs):
            job = jobs.start(*args, **kwargs)
            for _ in range(250):
                result = jobs.get(job["id"])
                if result["status"] != "running":
                    self.assertEqual(result["status"], "done")
                    return result
                time.sleep(0.01)
            self.fail("mail job stalled")

        with (
            patch.object(analyst, "analyze", side_effect=AssertionError("activity tools")),
            patch.object(mr, "headers", return_value=([self.row], "")),
        ):
            first = ask("昨天有什么邮件吗", "test", False)
            self.assertNotIn("secret", json.dumps(first))
            self.assertEqual(first["items"][0]["subject"], self.row.subject)
            self.assertNotIn("North Gate", str(self.chat.call_args))
            self.session.GetItemFromID.assert_not_called()
            with self.assertRaises(ValueError):
                jobs.start(
                    "读第1封邮件", "test", None, mail_parent=first["id"], conversation_id="c_000000000000"
                )
            now = 10.0
            follow = ask(
                "读第1封邮件",
                "test",
                None,
                mail_parent=first["id"],
                conversation_id=first["conversation_id"],
            )
            self.assertIn("North Gate", follow["excerpt"])
            self.assertFalse(conversations.recent_turns(self.db, first["conversation_id"], 10))
            now = 599.0
            self.assertIsNotNone(jobs.get(first["id"]))
            now = 600.0
            self.assertIsNone(jobs.get(first["id"]))
            self.assertIsNotNone(jobs.get(follow["id"]))
            jobs.invalidate_mail()
            self.assertIsNone(jobs.get(follow["id"]))
