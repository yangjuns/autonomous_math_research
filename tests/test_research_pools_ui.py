"""uv run --offline --with playwright python -m unittest tests.test_research_pools_ui"""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import unittest
from urllib.parse import urlsplit

import monitor

try:
    from playwright.sync_api import expect, sync_playwright
except ModuleNotFoundError:
    sync_playwright = None

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sync_playwright, "Requires the dashboard Playwright environment")
class PoolDashboard(unittest.TestCase):
    def setUp(self):
        env = os.environ.copy()
        if (ROOT / ".tools/browser-libs").is_dir():
            env["LD_LIBRARY_PATH"] = str(ROOT / ".tools/browser-libs")
        if (ROOT / ".tools/dashboard-fonts.conf").is_file():
            env.setdefault("FONTCONFIG_FILE", str(ROOT / ".tools/dashboard-fonts.conf"))
        browser = self.enterContext(sync_playwright()).chromium.launch(env=env)
        self.addCleanup(browser.close)
        page = self.page = browser.new_page()
        now = datetime(2026, 12, 17, 3, tzinfo=timezone.utc)
        page.clock.install(time=now - timedelta(seconds=1))
        page.clock.pause_at(now)
        at = int(now.timestamp())
        self.code = 200
        self.post_code = 204
        self.pool_requests = []
        self.paper_requests = []
        self.papers = None
        self.paper_code = 200
        self.pool_headers = {"X-Lab-Token": "test-token"}
        self.report = dict(state="running", updated=at, reason="", low=20, high=50, dispatch_paused=False,
                           pools=dict(thinker=dict(active=0, limit=3), researcher=dict(active=9, limit=10),
                                      reviewer=dict(active=3, limit=3)),
                           queue=dict(screen=2, ready=22, review=8),
                           totals=dict(accepted=3, rejected=4, failed=0, held=1),
                           recent=[dict(id="d5c1", at=at - 3, state="等待复审")])

        def route(req):
            path = urlsplit(req.request.url).path
            if path == "/architecture":
                req.fulfill(body=monitor.dashboard_page(path), content_type="text/html; charset=utf-8")
            elif path == "/api/research-pools":
                self.pool_requests.append(req.request)
                if req.request.method == "POST":
                    if self.post_code == 204:
                        self.report["dispatch_paused"] = req.request.post_data_json == {"action": "stop"}
                    req.fulfill(status=self.post_code)
                else:
                    req.fulfill(json=self.report, status=self.code, headers=self.pool_headers)
            elif path == "/api/publication":
                self.paper_requests.append(req.request)
                req.fulfill(body=json.dumps(self.papers), content_type="application/json", status=self.paper_code)
            elif path == "/api/architecture":
                req.fulfill(json=dict(at=at, hypotheses=dict(x=10, live=1, roles=dict(
                    thinker_draft=1, thinker_audit=0, research_draft=0, research_audit=0))))
            elif path in ("/style.css", "/architecture.css", "/architecture.js"):
                req.fulfill(path=ROOT / "dashboard" / path[1:])
            else:
                req.fulfill(status=204)

        page.route("**/*", route)
        page.goto("http://dashboard.invalid/architecture")
        self.counts = page.locator("#pools-workers b")
        self.state = page.locator("#pools-state")
        self.toggle = page.locator("#pools-toggle")
        expect(self.state).to_have_text("运行中")
        expect(page.locator("#connection")).to_have_text("已连接")

    def test_stop_and_start_read_back_switch_independently_of_heartbeat(self):
        expect(self.toggle).to_have_accessible_name("停止自动研究")
        self.toggle.click()
        # The scheduler may still be finishing its current iteration.
        expect(self.toggle).to_have_accessible_name("启动自动研究")
        expect(self.state).to_have_text("正在停止派发")
        expect(self.page.locator("#pools-control-note")).to_contain_text("API 费用")
        expect(self.counts).to_have_text(["0 / 3", "9 / 10", "3 / 3"])
        self.page.set_viewport_size(dict(width=320, height=844))
        self.assertTrue(self.page.locator("#research-pools").evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.report.update(state="paused", reason="等待授权")
        self.toggle.click()
        expect(self.toggle).to_have_accessible_name("停止自动研究")
        expect(self.state).to_have_text("已暂停")
        expect(self.page.locator("#pools-reason")).to_have_text("等待授权")
        self.assertEqual([r.method for r in self.pool_requests], ["GET", "POST", "GET", "POST", "GET"])
        for request, action in zip(self.pool_requests[1::2], ("stop", "start")):
            self.assertEqual(request.headers.get("x-lab-token"), "test-token")
            self.assertEqual(request.headers.get("content-type"), "application/json")
            self.assertEqual(request.post_data_json, {"action": action})

    def test_rejected_stop_and_missing_control_data(self):
        self.post_code = 409
        self.toggle.evaluate("button => { button.click(); button.click() }")
        expect(self.page.locator("#pools-control-error")).to_be_visible()
        expect(self.toggle).to_have_accessible_name("停止自动研究")
        expect(self.toggle).to_be_enabled()
        self.assertEqual(sum(r.method == "POST" for r in self.pool_requests), 1)
        self.report["dispatch_paused"] = None
        self.page.locator("#refresh").click()
        expect(self.toggle).to_be_disabled()
        self.report["dispatch_paused"] = True
        self.page.locator("#refresh").click()
        expect(self.toggle).to_be_enabled()
        self.pool_headers.clear()
        self.page.locator("#refresh").click()
        expect(self.toggle).to_be_disabled()

    def test_queue_and_history_without_retired_panels(self):
        page = self.page
        # An older /api/architecture response can still include hypotheses.
        expect(page.locator("#hypotheses, #lean-pool, a[href='#lean-pool']")).to_have_count(0)
        expect(page.get_by_role("heading", name="旧版共享池")).to_have_count(0)
        expect(page.get_by_role("heading", name="Lean 验证池")).to_have_count(0)
        expect(self.counts).to_have_text(["0 / 3", "9 / 10", "3 / 3"])
        expect(page.locator("#pools-data > .queue-counts b")).to_have_text(["2 题", "22 题", "8 题"])
        expect(page.locator("#pools-levels")).to_contain_text("少于 20 题时开始补题，达到 50 题时暂停补题")
        page.locator("#pools-history summary").click()
        expect(page.locator("#pools-accepted")).to_have_text("3 题")
        expect(page.locator("#pools-recent")).to_contain_text("等待复审")
        self.report["state"] = "paused"
        self.report["reason"] = "等待授权"
        page.clock.run_for(1100)
        expect(self.state).to_have_text("已暂停")
        expect(page.locator("#pools-reason")).to_have_text("等待授权")
        expect(page.locator("#pools-recent")).to_be_visible()
        for width in (1280, 780, 390, 320):
            page.set_viewport_size(dict(width=width, height=844))
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), width)
            self.assertTrue(page.locator("#research-pools").evaluate("el => el.scrollWidth <= el.clientWidth"), width)

    def test_paper_patrol_is_separate_from_scheduler_state(self):
        page = self.page
        expect(page.locator("#paper-state")).to_have_text("状态未知")
        self.papers = dict(at=self.report["updated"], assess=7, pool_assess=2,
                           formalize=1, verify=3, release=0, pool_total=3,
                           pool_counts=dict(assess=2, hold=1, formalize=0, verify=0, release=0))
        self.code = 503
        page.locator("#refresh").click()
        expect(self.state).to_have_text("调度状态未知")
        expect(page.locator("#paper-state")).to_have_text("已连接")
        expect(page.locator("#paper-all, #paper-counts")).to_have_count(0)
        expect(page.locator("#branch-total")).to_have_text("3")
        expect(page.locator("#branch-assess")).to_have_text("2")
        expect(page.locator("#branch-formalize")).to_have_text("0")
        self.code = 200
        self.report["papers"] = dict(self.papers)
        self.papers["at"] -= 301
        page.locator("#refresh").click()
        expect(self.state).to_have_text("运行中")
        expect(page.locator("#branch-assess")).to_have_text("—")
        expect(page.locator("#paper-patrol")).to_contain_text("暂无近期")
        self.paper_code = 503
        page.locator("#refresh").click()
        expect(page.locator("#paper-state")).to_have_text("状态未知")
        page.evaluate("Object.defineProperty(document,'hidden',{configurable:true,value:true})")
        initial = len(self.paper_requests)
        page.clock.run_for(3200)
        self.assertEqual(len(self.paper_requests), initial)

    def test_stale_or_unavailable_data_do_not_look_idle(self):
        self.report["updated"] -= 61
        self.page.locator("#refresh").click()
        expect(self.state).to_have_text("调度回报已过期")
        expect(self.counts).to_have_text(["未知"] * 3)
        expect(self.page.locator("#pools-data")).to_be_hidden()
        expect(self.toggle).to_be_enabled()
        self.report["dispatch_paused"] = True
        self.page.locator("#refresh").click()
        expect(self.toggle).to_be_disabled()
        self.code = 503
        self.page.locator("#refresh").click()
        expect(self.state).to_have_text("调度状态未知")
        expect(self.toggle).to_be_disabled()
        expect(self.page.locator("#connection")).to_have_text("已连接")
        self.code = 200
        self.report["updated"] += 61
        self.report["pools"]["researcher"]["active"] = 11
        self.page.locator("#refresh").click()
        expect(self.counts).to_have_text(["0 / 3", "未知", "3 / 3"])
