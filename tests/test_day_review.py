"""Day review regressions use synthetic app names and a temporary ledger only."""
import tempfile
import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.models import ActiveWindowSnapshot
from focusledger.services import analyst, changes, conversations, day_review, llm
from focusledger.services.activity import record_activity_snapshot

DAY = date(2026, 8, 15)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = replace(build_default_config(Path(folder.name)), memory_enabled=False)
        self.db = connect(self.cfg.database_path)
        self.addCleanup(self.db.close)
        apply_migrations(self.db)
        self.cid = conversations.start(self.db, "page")
        self.start = datetime.combine(DAY, datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=14)
        self.sample(0, 125, "chrome.exe")
        self.sample(125, 68, "ChatGPT.exe")
        self.sample(193, 50, "Claude.exe")

    def sample(self, offset, count, name):
        for i in range(offset, offset + count):
            snap = ActiveWindowSnapshot(self.start + timedelta(seconds=10*i), 1, name, None,
                                        "private-test-title", "x")
            record_activity_snapshot(self.db, device_id="demo", snapshot=snap,
                                     segment_gap_seconds=15, idle_seconds=0)

    def ask(self, q, prev=None):
        plan = day_review.resolve(q, prev, DAY)
        self.assertIsNotNone(plan, q)
        return day_review.answer(self.db, self.cfg, q, self.cid, plan, today=DAY)

    def test_narrative_distinguishes_sleep_and_mixed_apps(self):
        ledger = analyst.Ledger(self.db, self.cfg)
        analyst.tool_mark_absent(ledger, {"date": str(DAY), "start_time": "14:00",
                                         "end_time": "14:03", "label": "sleep"})
        changes.apply(self.db, self.cfg, ledger.proposals[0])
        with patch.object(llm, "chat", side_effect=AssertionError("no LLM needed")):
            result = self.ask("呃，今天我都干了些什么呀？")
        self.assertIn("14:00 到 14:03", result.answer)
        self.assertIn("睡眠", result.answer)
        self.assertIn("切换", result.answer)
        self.assertIn("ChatGPT", result.answer)
        self.assertNotIn("|", result.answer)
        self.assertNotIn("private-test-title", str(result.tool_calls))
        self.assertNotIn("屏幕前", result.answer)
        self.assertIn("无法直接衡量", self.ask_effort_after_correction())

    def ask_effort_after_correction(self):
        self.approve("Chat G P T")
        return self.ask("那我今天工作效率如何？").answer

    def approve(self, name):
        ledger = analyst.Ledger(self.db, self.cfg)
        result = analyst.tool_correct_category(ledger, {"scope": "process", "pattern": name,
                                                        "category": "productive_core"})
        self.assertGreater(result["preview"]["last_7_tracked_days"]["matching_hours"], 0)
        return changes.apply(self.db, self.cfg, ledger.proposals[0])

    def test_resolve_before_approval_and_undo(self):
        ledger = analyst.Ledger(self.db, self.cfg)
        result = analyst.tool_correct_category(ledger, {"scope": "process", "pattern": "chatgpt",
                                                        "category": "productive_core"})
        self.assertEqual(result["preview"]["pattern"], "chatgpt.exe")
        self.assertEqual(self.db.execute("SELECT count(*) FROM manual_corrections").fetchone()[0], 0)
        record = changes.apply(self.db, self.cfg, ledger.proposals[0])
        q = "还有哪些应用被归为了 productive core"
        self.assertIn("ChatGPT", self.ask(q).answer)
        changes.undo(self.db, self.cfg, record["id"])
        self.assertNotIn("ChatGPT", self.ask(q).answer)
        self.assertIn("先看你手动", self.ask("什么样的应用才会被归为核心工作").answer)

    def test_failed_verification_rolls_back(self):
        with patch.object(changes, "_set_correction", return_value=None):
            with self.assertRaises(changes.ChangeError):
                self.approve("Claude")
        self.assertEqual(self.db.execute("SELECT count(*) FROM change_log").fetchone()[0], 0)

    def test_ambiguous_or_unseen_target_creates_no_proposal(self):
        self.sample(243, 20, "Chat GPT.exe")
        ledger = analyst.Ledger(self.db, self.cfg)
        for name in ("other", "Chat G P T", "(unknown)"):
            result = analyst.run_tool(ledger, "correct_category", {"scope": "process", "pattern": name,
                                                                   "category": "productive_core"})
            self.assertIn("error", result)
        self.assertFalse(ledger.proposals)

    def test_chat_style_only_follows_the_current_user_thread(self):
        def save(q, a):
            conversations.append_turn(self.db, self.cid, q, a, "test")

        save("不要再给我表格，用自然语言", "")
        for _ in range(6):
            save("然后呢？", "用表格")
        self.assertTrue(conversations.wants_prose(self.db, self.cid, "继续", []))
        self.assertFalse(conversations.wants_prose(self.db, self.cid, "这次用表格", []))
        other = conversations.start(self.db, "page")
        self.assertFalse(conversations.wants_prose(self.db, other, "继续", []))
        self.assertEqual(conversations.response_style("好多表哥不想看了"), "prose")

    def test_safe_routes_and_followups(self):
        prior = {"model": day_review.MODELS["day"], "question": "今天干了啥", "answer": "今天",
                 "created_at": datetime.combine(DAY, datetime.min.time()).astimezone().isoformat()}
        for q in ("我不想看工具结果，给我说说吧", "现在呢"):
            self.assertEqual(day_review.resolve(q, prior, DAY).kind, "day")
        self.assertIsNone(day_review.resolve("现在呢", None, DAY))
        self.assertIsNone(day_review.resolve("现在呢", prior, DAY + timedelta(days=1)))
        for q in ("昨天和今天干了什么", "今天工作效率如何？用表格", "今天哪些邮件要处理",
                  "今天干了什么，帮我标记午休", "今天玩游戏多久", "上周干了什么", "把浏览器归为核心工作",
                  "我今天在 Chrome 里做了什么", "我今天下午干了什么", "今天做了哪些项目"):
            self.assertIsNone(day_review.resolve(q, prior, DAY), q)
        self.assertEqual(day_review.resolve("我今天用 AI 比较多，在等 AI 回复，也干了很多活", None, DAY).kind,
                         "effort")

    def test_self_reports_do_not_come_from_assistant_text_or_another_thread(self):
        now = date.today()
        conversations.append_turn(self.db, self.cid, "今天如何", "我在等AI回复", "test")
        other = conversations.start(self.db, "page")
        conversations.append_turn(self.db, other, "我在等AI回复", "", "test")
        def get():
            return day_review._self_report(self.db, self.cid, "", now)

        self.assertEqual(get(), (False, False))
        conversations.append_turn(self.db, self.cid, "我下午在 vibe coding，也在等 AI 回复，休息确实不是不是什么工作", "", "test")
        self.assertEqual(get(), (True, True))
        conversations.append_turn(self.db, self.cid, "我没有在等 AI 回复", "", "test")
        self.assertEqual(get(), (False, True))
        self.assertEqual(day_review._self_report(self.db, self.cid, "", now+timedelta(days=1)), (False, False))

    def test_questions_and_plans_are_not_self_reports(self):
        for q in ("我今天写代码了吗", "我是不是在写代码", "我等 AI 回复多久了", "我打算写代码", "我昨天在写代码"):
            self.assertEqual(day_review._self_report(self.db, self.cid, q, date.today()), (False, False), q)

    def test_model_retries_labeled_metrics_and_falls_back_without_tables(self):
        call = {"message": {"tool_calls": [{"function": {"name": "day_summary", "arguments": {"date": str(DAY)}}}]}}
        wrong = {"message": {"content": "你坐在电脑前约0.7小时"}}
        table = {"message": {"content": "|项目|小时|\n|---|---|\n|专注|0.7|"}}
        with (
            patch.object(llm, "model_capabilities", return_value=("tools",)),
            patch.object(llm, "chat", side_effect=[call, wrong, table, table]),
        ):
            reply = analyst.analyze(self.db, self.cfg, "用自然语言描述，不要表格", tool_mode="native")
        self.assertNotIn("|", reply.answer)
        self.assertIn("记录覆盖", reply.answer)
        self.assertNotIn("坐在电脑前", reply.answer)
        self.assertEqual(len(reply.corrections), 2)
        self.assertIsNotNone(analyst._answer_issue("你的工作效率是45.3%", False))
        self.assertIsNone(analyst._answer_issue("键鼠加权时长占记录时长的45.3%", False))
        self.assertIsNotNone(analyst._answer_issue("未知类别可能是锁屏", False))
        self.assertIsNotNone(analyst._answer_issue("未分类的应用，可能是系统界面", False))
        self.assertIsNotNone(analyst._answer_issue("说明这段时间您一直在操作电脑", False))
        self.assertIsNotNone(analyst._answer_issue("- 今天使用了浏览器", True))
        self.assertIsNone(analyst._answer_issue("你有一些未分类的活动。", True))
