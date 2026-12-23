"""Regressions for a persistent main thread, calendar answers, and local tips."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import analyst, conversations, proactive, sensors, settings, weekly


class CalendarTests(unittest.TestCase):
    def test_time_and_week_boundaries(self):
        self.assertEqual(weekly.previous_monday(date(2026, 1, 1)), date(2025, 12, 22))
        self.assertEqual(weekly.previous_monday(date(2026, 1, 5)), date(2025, 12, 29))
        dates = weekly.week(date(2026, 2, 23)) + weekly.week(date(2026, 3, 2))[:-1]
        self.assertEqual(weekly.latest_covered(dates, date(2026, 3, 10)), date(2026, 2, 23))
        self.assertIsNone(weekly.latest_covered(dates[-7:], date(2026, 3, 10)))
        self.assertIsNone(weekly.latest_covered(dates, date(2026, 3, 1)))

    def test_scoped_chain(self):
        today = date(2026, 3, 10)
        monday = date(2026, 3, 2)
        prior = None
        for q, focus in [("我上周打游戏打了多久，平均每天多长时间，都玩了哪些游戏", "gaming"),
                         ("我每天用在娱乐上多久，上周", "entertainment"),
                         ("我在娱乐上都干了些啥", "entertainment"), ("那你仔细识别一下呢", "entertainment"),
                         ("那具体玩了什么", "gaming")]:
            current = today if "上周" in q else today + timedelta(days=15)
            self.assertEqual(weekly.resolve(q, prior, current), weekly.Plan(monday, focus))
            prior = dict(model=weekly.MODEL, answer=f"{monday} 至 2026-03-08 · {weekly.HEADINGS[focus]}\n6 天")
        self.assertEqual(weekly.resolve("最近的完整记录的周是哪个周", prior, today), weekly.Plan(None,"coverage"))
        for q in ["今天有哪些游戏", "上周日玩了什么游戏", "上周娱乐和本周比较", "我想安装一个游戏",
                  "上周有什么邮件", "帮我把上周游戏改成工作", "我想学习游戏开发", "帮我写个周报",
                  "上周看的游戏视频有哪些", "帮我提醒上周打游戏的朋友"]:
            self.assertIsNone(weekly.resolve(q, prior, today), q)
        self.assertIsNone(weekly.resolve("那具体玩了什么", dict(prior, model="chat"), today))

    def test_category_first_not_all_browser_hours(self):
        day = date(2026, 3, 2)
        ledger = Mock()
        ledger.dates_between.return_value = ["2026-03-02", "2026-03-04"]
        def seg(category, seconds, app="chrome.exe", site="bilibili.com"):
            return dict(category=category, process_name=app, site=site, duration_seconds=seconds, window_title="PRIVATE")
        ledger.day.side_effect = [
            analyst.DayFacts(str(day), [seg("learning_general",7200), seg("entertainment",1200),
                             seg("gaming",3600,"Example.exe"), seg("gaming",600,"SteamWebHelper.exe"),
                             seg("entertainment",60, site="PRIVATE.school")], []),
            analyst.DayFacts("2026-03-04", [seg("admin",300)], [])]
        report = weekly.collect(ledger, day)
        self.assertEqual(report["seconds"]["entertainment"],1260)
        self.assertEqual(report["top_sources"]["entertainment"][0], ("bilibili.com",1200))
        self.assertEqual(report["platform_seconds"],600)
        self.assertEqual(report["days"],2)
        self.assertNotIn("PRIVATE", json.dumps(report))
        result = weekly.render(report, "entertainment", detail=True)
        for expected in ["2/7", "1 小时 31 分钟", "平均 46 分钟", "平台组件", "每天的主要来源",
                         "03-03 周二 | 缺记录", "03-04 周三 | 0 分钟"]:
            self.assertIn(expected, result)
        ledger.dates_between.return_value=[]
        self.assertIn("没有可用记录", weekly.render(weekly.collect(ledger, day),"overview"))


class ThreadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = build_default_config(Path(temp.name))
        self.db = connect(self.config.database_path)
        self.addCleanup(self.db.close)
        apply_migrations(self.db)

    def test_page_cursor_across_ties_and_insertions(self):
        turns = [dict(question=str(i), answer="test") for i in range(43)]
        cid = conversations.start(self.db, "page", history=turns)
        page = conversations.page_history(self.db)
        self.assertEqual(len(page["turns"]), conversations.PAGE_SIZE)
        seen = page["turns"]
        conversations.append_turn(self.db, cid, "new", "answer", "test")
        while page["before"]:
            page = conversations.page_history(self.db, cid, before=page["before"])
            seen = page["turns"] + seen
        self.assertEqual([r["question"] for r in seen],[str(i) for i in range(43)])
        other = conversations.start(self.db, "cli")
        foreign = conversations.append_turn(self.db, other,"foreign","answer","model")
        with self.assertRaises(ValueError):
            conversations.page_history(self.db, cid, before=foreign)
        with self.assertRaises(ValueError):
            conversations.page_history(self.db, other)

    def test_recall_scope_and_curator_budget(self):
        cid = conversations.start(self.db,"page")
        other = conversations.start(self.db,"page")
        conversations.append_turn(self.db,other,"旧项目 Atlas 另一个线程","bad","x")
        conversations.append_turn(self.db,cid,"旧项目 Atlas 是哪一个","do not quote assistant","x")
        for i in range(30):
            tid = conversations.append_turn(self.db,cid,f"unrelated {i}","answer","x")
        recalled = conversations.recall_questions(self.db,cid,"之前提过的 Atlas 呢？",4)
        self.assertEqual([r["excerpt"] for r in recalled],["旧项目 Atlas 是哪一个"])
        self.assertEqual(conversations.recall_questions(self.db,cid,"Atlas",4),[])
        self.assertEqual(conversations.questions_through(self.db,cid,tid),[f"unrelated {i}" for i in range(21,30)])

    def test_dismissal_permissions_and_local_only(self):
        registry = sensors.Registry(self.config, lambda db,config: dict(stale=False,status="running"))
        now = datetime.now().astimezone()
        monday = weekly.previous_monday(now.date())
        self.db.execute("INSERT INTO activity_segments(id,device_id,local_date,started_at,ended_at,"
                        "duration_seconds,source,created_at,updated_at,process_name) "
                        "VALUES('t','pc',?,'a','b',60,'test','x','x','PRIVATE')",(str(monday),))
        self.db.commit()
        def get():
            return registry.catalog(overview=True)["sensors"][0]
        self.assertIn("1/7", get()["suggestion"]["detail"])
        self.assertNotIn("PRIVATE", json.dumps(get()))
        registry.command("activity","dismiss",{})
        self.assertNotIn("suggestion", get())
        settings.set_setting(self.db,"dashboard.dismissed.activity","2000-01-01")
        registry.command("activity","permission",dict(name="suggestions",enabled=False))
        self.assertNotIn("suggestion", get())
        registry.command("activity","permission",dict(name="suggestions",enabled=True))
        registry.command("activity","permission",dict(name="overview",enabled=False))
        self.assertNotIn("suggestion", get())

    def test_mail_reminders_are_not_unread_or_action_claims(self):
        now = datetime(2026, 3, 1, 10, tzinfo=timezone.utc)
        stats = dict(linked_count=2,last_read=now.isoformat(),totals=dict(inbox=5))
        grants = dict(analyst=True,outlook=True,history=True,overview=True,suggestions=True)
        item = dict(id="mail", permissions=grants, state="ready",summary=stats)
        self.assertIn("question",proactive.suggestion(self.db,item,now))
        grants["analyst"] = False
        self.assertEqual(proactive.suggestion(self.db,item,now)["route"],"mail")
        self.assertIn("24",proactive.suggestion(self.db,item,now+timedelta(days=2))["detail"])
        grants["history"] = False
        self.assertIsNone(proactive.suggestion(self.db,item,now))
        hours = [{"focus":3000} for _ in range(24)]
        self.assertIn("休息",proactive.activity_tip(self.db,dict(hours=hours),now)["title"])
