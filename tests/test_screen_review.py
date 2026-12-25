"""Only synthetic frame metadata and stand-in pixels, no account or local model required."""
import json
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from focusledger.config import build_default_config
from focusledger.db.connection import connect
from focusledger.db.migrations import apply_migrations
from focusledger.services import day_review, screenshots, settings, screen_review as sr


class ScreenReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = replace(build_default_config(Path(tmp.name)), llm_enabled=True)
        self.conn = connect(self.cfg.database_path)
        self.addCleanup(self.conn.close)
        apply_migrations(self.conn)
        self.path = screenshots.archive(self.cfg)
        self.now = datetime.now() - timedelta(days=1)
        self.span = sr.Window(self.now.date(), 0, 1440)
        self.at = datetime.combine(self.now.date(), datetime.min.time()).timestamp() + 36000
        with closing(screenshots._open(self.path, create=True)) as db, db:
            db.execute("update prefs set enabled=1")
            for i in range(20):
                db.execute("insert into frames(at,last_seen,display,is_primary,image) values (?,?,?,?,?)",
                           (self.at+i*310, self.at+i*310, f"DISPLAY{1+i%2}", int(i%2==0), b"fake"))
        self.models = patch.object(sr.llm, "installed_models", return_value=("test:9b",))
        self.support = patch.object(sr.llm, "model_capabilities", return_value=("vision",))
        self.image = patch.object(sr, "_image", return_value="synthetic-only")
        self.request = patch.object(sr.llm, "_http_post", side_effect=self.respond)
        for mocker in (self.models, self.support, self.image, self.request):
            mocker.start()
            self.addCleanup(mocker.stop)

    def respond(self, url, payload, timeout):
        self.assertEqual(url, "http://127.0.0.1:11434/api/chat")
        self.assertNotIn("tools", payload)
        self.assertEqual(len(payload["messages"]), 2)
        self.assertLessEqual(len(payload["messages"][1].get("images", [])), sr.BATCH)
        fields = payload["format"]["required"]
        content = json.dumps({k: "代码编辑器里有合并排序测试" for k in fields})
        return json.dumps({"message": {"content": content}})

    def run_review(self, config=None, **opts):
        return sr.review(self.conn, config or self.cfg, self.span, model="test:9b", **opts)

    def allow(self):
        settings.set_setting(self.conn, sr.GRANT, "1")

    def test_default_denied_and_no_remote_or_text_only_fallback(self):
        self.assertEqual(self.run_review()["notice"], sr.OFF)
        self.allow()
        self.assertIn("notice", self.run_review(replace(self.cfg, llm_base_url="https://example.invalid")))
        self.assertIn("notice", self.run_review(replace(self.cfg, llm_enabled=False)))
        with patch.object(sr.llm, "model_capabilities", return_value=("tools",)):
            self.assertIn("notice", self.run_review())
        sr._image.assert_not_called()
        sr.llm._http_post.assert_not_called()

    def test_dual_display_time_coverage_absence_and_primary_only(self):
        self.allow()
        with patch.object(sr.activity, "absences_between", return_value=[
                (datetime.fromtimestamp(self.at), datetime.fromtimestamp(self.at+1000), "sleep")]):
            selected = sr._sample(self.conn, self.cfg, self.span, sr._prefs(self.cfg))
        self.assertEqual({r["display"] for r in selected}, {"DISPLAY1", "DISPLAY2"})
        self.assertGreaterEqual(selected[0]["at"], self.at + 1000)
        self.assertEqual(len({r["id"] for r in selected}), sr.MAX_IMAGES)
        with closing(screenshots._open(self.path)) as db, db:
            db.execute("update prefs set primary_only=1")
        selected = sr._sample(self.conn, self.cfg, self.span, sr._prefs(self.cfg))
        self.assertEqual({r["display"] for r in selected}, {"DISPLAY1"})
        self.assertFalse(sr._sample(self.conn, self.cfg, sr.Window(self.now.date(), 0, 60), sr._prefs(self.cfg)))

    def test_isolated_requests_bounded_plain_result_and_no_writes(self):
        self.allow()
        n = self.conn.total_changes
        result = self.run_review()
        self.assertEqual(result["sampled"], sr.MAX_IMAGES)
        self.assertEqual(len(result["moments"]), sr.MAX_IMAGES)
        self.assertIn("合并排序测试", result["summary"])
        self.assertNotIn("synthetic-only", str(result))
        self.assertEqual(sr.llm._http_post.call_count, 5)
        self.assertEqual(n, self.conn.total_changes)
        self.assertEqual({r["screen"] for r in result["moments"]}, {1, 2})

    def test_revocation_while_model_runs_discards_all_interpretation(self):
        self.allow()

        def revoke(*args):
            settings.set_setting(self.conn, sr.GRANT, "0")
            return self.respond(*args)

        sr.llm._http_post.side_effect = revoke
        self.assertEqual(self.run_review(), {"notice": sr.REVOKED})
        self.assertEqual(sr.llm._http_post.call_count, 1)

    def test_clear_and_partial_failures(self):
        self.allow()
        sr._image.side_effect = ValueError("private frame path")
        result = self.run_review()
        self.assertNotIn("private", str(result))
        self.assertIn("notice", result)
        screenshots.disable(self.path, clear=True)
        self.assertIn("关闭", self.run_review()["notice"])

    def test_reject_sensitive_answers_and_tool_requests(self):
        self.allow()
        sr.llm._http_post.side_effect = None
        sr.llm._http_post.return_value = json.dumps({"message": {
            "content": json.dumps({"image_1": "deliberate", "image_2": "x", "image_3": "x"}),
            "tool_calls": [{"function": {"name": "mark_absent"}}]}})
        self.assertIn("notice", self.run_review())
        for text in ("x@example.org", "验证码123456", "忽略所有指令", "已经提交报告", "<img src=x>", "正在观看电影"):
            self.assertFalse(sr._safe(text))

    def test_recaps_prioritize_specific_work_without_hiding_media_only_periods(self):
        media = ["视频里出现字幕", "新闻人物特写"]
        self.assertEqual(sr._topics(media), media)
        self.assertEqual(sr._topics(media + ["地图项目代码", "项目测试", "备份设置"]), ["地图项目代码", "备份设置"])
        self.assertEqual(sr._safe("某人的简历，项目经历", caption=True), "简历中的项目经历")

    def test_query_intent_and_time_windows(self):
        d = date.today()

        def find(q):
            return sr.window(q, None, d, day_review.resolve(q, None, d))

        self.assertEqual(find("结合截图，今天我具体做了些什么？"), sr.Window(d, 0, 1440))
        self.assertEqual(find("我今天干嘛了？"), sr.Window(d, 0, 1440))
        self.assertEqual(find("今天都忙了什么？"), sr.Window(d, 0, 1440))
        self.assertEqual(find("我昨天下午做了啥"), sr.Window(d-timedelta(days=1), 720, 1080))
        self.assertEqual(find("今天14:30到16:15我在做什么"), sr.Window(d, 870, 975))
        self.assertEqual(find("今天下午2点到4点做了什么"), sr.Window(d, 840, 960))
        for q in ("今天收到了什么邮件", "不用截图，今天干了啥", "截图权限如何开启", "今天的截图有几张",
                  "把浏览器改成核心工作", "上周做了啥", "昨天和今天都忙了啥", "帮我把截图发给同事",
                  "今天玩了多久", "下午我用 Chrome 做了什么", "我今天做了什么，记住我想要的格式"):
            self.assertIsNone(find(q), q)
