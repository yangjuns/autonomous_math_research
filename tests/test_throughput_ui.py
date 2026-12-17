"""Run with uv run --offline --with playwright python -m unittest tests.test_throughput_ui."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import monitor

try:
    from playwright.sync_api import expect, sync_playwright
except ModuleNotFoundError:
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sync_playwright, "Requires the dashboard Playwright environment")
class ResearchThroughput(unittest.TestCase):
    def setUp(self):
        env = os.environ.copy()
        if (ROOT / ".tools/browser-libs").is_dir():
            env["LD_LIBRARY_PATH"] = str(ROOT / ".tools/browser-libs")
        if (ROOT / ".tools/dashboard-fonts.conf").is_file():
            env.setdefault("FONTCONFIG_FILE", str(ROOT / ".tools/dashboard-fonts.conf"))
        pw = self.enterContext(sync_playwright())
        browser = pw.chromium.launch(env=env)
        self.addCleanup(browser.close)
        page = self.page = browser.new_page()
        now = datetime(2026, 12, 16, 16, tzinfo=timezone.utc)
        page.clock.install(time=now - timedelta(seconds=1))
        page.clock.pause_at(now)
        at = self.at = int(now.timestamp())
        self.status = 200
        self.report = dict(time=at, models=["gpt-6.3-astra", "model-b"], sources=2, unavailable=0,
                           calls=[dict(id="a1", model="gpt-6.3-astra", state="inflight",
                                       start=at - 120, end=None, stage="推导", transport="streaming")],
                           throughput=dict(at=at, unavailable=0, pairs=23, average=1.625, ready=7,
                                           failed=2, busy_s=900, busy_average=6.5))

        def route(req):
            path = urlsplit(req.request.url).path
            if path == "/calls":
                req.fulfill(body=monitor.dashboard_page(path), content_type="text/html; charset=utf-8")
            elif path == "/api/calls":
                req.fulfill(json=self.report, status=self.status)
            elif path in ("/style.css", "/calls.css", "/calls.js"):
                req.fulfill(path=ROOT / "dashboard" / path[1:])
            else:
                req.fulfill(status=204)

        page.route("**/*", route)
        page.goto("http://dashboard.invalid/calls")
        self.panel = page.locator("#throughput")
        self.values = self.panel.locator("#throughput-values")
        self.notice = self.panel.locator("#throughput-state")
        expect(self.values).to_be_visible()

    def refresh(self):
        with self.page.expect_response("**/api/calls*"):
            self.page.locator("#refresh").click()

    def test_research_hour_is_independent_of_chart_and_model(self):
        page = self.page
        expect(self.panel).to_contain_text("近 1 小时")
        expect(self.panel).to_contain_text("不随图表筛选")
        expect(self.panel).to_contain_text("GPT-6.3 Astra 分离研究")
        expect(self.panel).to_contain_text("平均并发含空档")
        expect(self.panel).to_contain_text("收齐初稿和模型复审计 1 对，独立验收另计")
        expect(self.values).to_contain_text("有请求在途 15 分 0 秒 · 期间平均并发 6.50 路")
        expected = ["23 对", "1.63 路", "7 题", "2 次"]
        for width in (1280, 761, 390, 320):
            page.set_viewport_size(dict(width=width, height=844))
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width)
            self.assertTrue(self.panel.evaluate("el => el.scrollWidth <= el.clientWidth"), width)
            self.assertGreater(self.panel.bounding_box()["y"], page.locator("#plot").bounding_box()["y"])
            expect(self.values.locator("dd")).to_have_text(expected)
        for hours in (6, 24, 1):
            page.locator(f'button[data-hours="{hours}"]').click()
            expect(page.locator("#plot")).to_have_attribute(
                "aria-label", f"全部模型近 {hours} 小时并发峰值 1，当前在途 1。使用左右方向键查看具体时刻。")
            expect(self.values.locator("dd")).to_have_text(expected)
        page.locator('button[data-model="model-b"]').click()
        expect(page.locator("#inflight-count")).to_have_text("0")
        expect(page.locator("#throughput-other")).to_be_visible()
        expect(self.values.locator("dd")).to_have_text(expected)
        page.locator('button[data-model="gpt-6.3-astra"]').click()
        expect(page.locator("#throughput-other")).to_be_hidden()
        expect(page.locator("#inflight-count")).to_have_text("1")
        self.report["throughput"]["pairs"] = 24
        line = page.locator("#line").get_attribute("d")
        page.clock.run_for(3000)
        expect(page.locator("#throughput-pairs")).to_have_text("24")
        expect(page.locator("#line")).to_have_attribute("d", line)

    def test_missing_stale_and_failed_snapshots_are_distinct_from_zero(self):
        q = self.report["throughput"]
        q.update(pairs=0, ready=0, failed=0, average=0, busy_s=0, busy_average=None)
        self.refresh()
        expect(self.values.locator("dd")).to_have_text(["0 对", "0.00 路", "0 题", "0 次"])
        expect(self.values).to_contain_text("近 1 小时没有研究请求在途")
        q.update(unavailable=1)
        self.refresh()
        expect(self.notice).to_contain_text("部分研究记录缺失")
        expect(self.values).to_be_hidden()
        q.update(unavailable=0, average=None)
        self.refresh()
        expect(self.notice).to_contain_text("暂不可用")
        expect(self.values).to_be_hidden()
        q.update(average=.0001, busy_s=.36, busy_average=1, at=self.at+60)
        self.refresh()
        expect(self.notice).to_contain_text("采样时间异常")
        expect(self.values).to_be_hidden()
        q.update(at=self.at-14)
        self.refresh()
        expect(self.values).to_contain_text("<0.01")
        self.page.clock.run_for(2000)
        expect(self.notice).to_contain_text("已过期")
        expect(self.values).to_be_hidden()
        del self.report["throughput"]
        self.refresh()
        expect(self.notice).to_contain_text("暂不可用")
        expect(self.values).to_be_hidden()
        self.report["throughput"] = dict(q, at=self.at)
        self.refresh()
        expect(self.values).to_be_visible()
        self.status = 503
        self.refresh()
        expect(self.notice).to_contain_text("同步中断")
        expect(self.values).to_be_hidden()
        self.status = 200
        self.refresh()
        expect(self.values).to_be_visible()
