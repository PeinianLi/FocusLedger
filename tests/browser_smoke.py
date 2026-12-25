"""End-to-end dashboard tests on a throwaway ledger. Run with scripts/verify.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from test_server import ServerTestCase

from focusledger.db.connection import db_session
from focusledger.services import analyst, llm
from focusledger.services.report import render_report_html


class DashboardBrowserTests(ServerTestCase):
    def test_live_and_snapshot(self):
        # This fixture creates synthetic PyCharm samples and a separate loopback server.
        # Use an ephemeral browser profile, no connectors, and no inference endpoint.
        with (
            patch.object(llm, "installed_models", return_value=("offline:9b",)),
            patch.object(llm, "chat", side_effect=AssertionError("unexpected model request")),
            sync_playwright() as playwright,
        ):
            browser = playwright.chromium.launch(
                headless=True, channel=os.environ.get("FOCUSLEDGER_BROWSER_CHANNEL") or None,
            )
            try:
                self.exercise(browser)
            finally:
                browser.close()

    def exercise(self, browser):
        page = browser.new_page(viewport={"width": 1440, "height": 940}, service_workers="block")
        page.set_default_timeout(8500)
        errors = []
        blocked = []
        page.on("pageerror", lambda error: errors.append(str(error)))

        def local_only(route):
            url = route.request.url
            if url.startswith((self.base_url + "/", "file:", "data:", "blob:")):
                route.continue_()
            else:
                blocked.append(route.request.resource_type)
                route.abort()

        page.route("**/*", local_only)
        page.goto(self.base_url)
        expect(page.locator(".fl-metric").first).to_be_visible()
        page.locator('nav a[href="#activity"]').click()
        expect(page.locator("svg.tl").first).to_be_visible()
        page.locator(".stage").first.hover()
        page.locator('nav a[href="#analyst"]').click()
        draft = page.get_by_label("向 AI 分析提问")
        expect(draft).to_be_editable()
        draft.fill("今天")
        draft.press("Shift+Enter")
        expect(draft).to_have_value("今天\n")
        draft.fill("今天我具体做了什么？")
        draft.press("Enter")
        expect(draft).to_have_value("")
        expect(page.locator(".fl-thread")).to_contain_text("本机日回顾")
        page.reload()
        expect(page.locator(".fl-thread")).to_contain_text("今天我具体做了什么")
        expect(draft).to_be_editable()

        def propose(conn, config, question, **options):
            ledger = analyst.Ledger(conn, config)
            analyst.tool_correct_category(ledger, {
                "scope": "process", "pattern": "PyCharm", "category": "admin",
            })
            options["on_proposal"](ledger.proposals[0])
            return analyst.AnalysisResult(question, "offline:9b", "等待确认", "answered", 1, 0.1)

        with patch.object(analyst, "analyze", propose):
            draft.fill("把 PyCharm 归类为管理")
            page.locator(".compose-send").click()
            card = page.locator(".proposal")
            expect(card).to_have_class("proposal pending")
            self.assertEqual(self.corrections(), 0)
            card.get_by_role("button", name="Approve").click()
            expect(card).to_have_class("proposal applied")
            self.assertEqual(self.corrections(), 1)
            card.get_by_role("button", name="Undo").click()
            expect(card).to_have_class("proposal undone")
            self.assertEqual(self.corrections(), 0)

        page.set_viewport_size({"width": 390, "height": 844})
        expect(draft).to_be_editable()
        draft.fill("窄屏输入")
        expect(draft).to_have_value("窄屏输入")

        with self.get("/api/report?date=today") as response:
            snapshot = render_report_html(json.load(response))
        report = Path(self._tmp.name) / "offline.html"
        report.write_text(snapshot, encoding="utf-8")
        page.set_viewport_size({"width": 1280, "height": 800})
        page.context.set_offline(True)
        page.goto(report.as_uri())
        expect(page.locator("svg.tl").first).to_be_visible()
        expect(page.locator(".compose-send")).to_have_count(0)
        self.assertFalse(errors, errors)
        self.assertFalse(blocked, blocked)

    def corrections(self):
        with db_session(self.config.database_path) as db:
            return db.execute("SELECT count(*) FROM manual_corrections").fetchone()[0]
