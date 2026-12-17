"""uv run --offline --with playwright python -B -m unittest tests.test_research_flow_ui"""

import unittest
from urllib.parse import parse_qs, urlsplit

from tests import test_research_pools_ui as pool_ui

STAGES = (
    "thinker",
    "candidates",
    "screen",
    "ready",
    "research",
    "review",
    "formalize",
    "cloud",
    "audit",
    "knowledge",
)


@unittest.skipUnless(
    pool_ui.sync_playwright, "Requires the dashboard Playwright environment"
)
class ResearchFlowUI(unittest.TestCase):
    # Reuse the frozen clock and fully intercepted pool endpoints without inheriting
    # the pool dashboard test cases. The first response intentionally has no flow.
    def setUp(self):
        pool_ui.PoolDashboard.setUp(self)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.nodes = self.page.locator("#flow-map > li")

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def load_flow(self):
        at = self.report["updated"]
        self.report["lean"] = {
            "state": "running",
            "updated": at,
            "active": 2,
            "limit": 2,
            "queue": {"formalize": 6, "cloud": 8, "audit": 3},
            "totals": {"verified": 11, "failed": 1, "held": 0},
        }
        self.report["flow"] = {
            "at": at,
            "retained": 2,
            "stages": {
                "thinker": 0,
                "screen": 1,
                "research": 9,
                "review": 2,
                "formalize": 1,
                "cloud": 0,
                "audit": 1,
            },
            "events": [
                {"at": at - 1, "stage": "screen", "outcome": "done"},
                {"at": at - 2, "stage": "research", "outcome": "rejected"},
                {"at": at - 40, "stage": "formalize", "outcome": "done"},
            ],
        }
        self.page.clock.run_for(1100)
        pool_ui.expect(self.page.locator("#flow-screen")).to_have_attribute(
            "data-mode", "working"
        )

    def test_separate_publication_loop(self):
        self.load_flow()
        page = self.page
        page.evaluate("document.documentElement.lang = 'en'")
        at = self.report["updated"]
        self.papers = dict(
            at=at, pool_total=1, last_intake=at-90,
            pool_counts=dict(assess=0, hold=1, deepen=0, merge=0, formalize=0,
                             verify=0, release=0, closed=0),
        )
        page.clock.run_for(1100)
        steps = page.locator("main > #research-pools + #paper-branch + #paper-cycle #flow-publication > li")
        expect = pool_ui.expect
        expect(page.locator("#research-flow #paper-cycle, #paper-cycle a[href='#flow-thinker']")).to_have_count(0)
        expect(page.locator("#paper-branch [lang=en]")).to_be_visible()
        expect(steps).to_have_count(6)
        expect(steps.locator("b:visible")).to_have_text(
            ["Collect", "Verify", "Compare", "Audit", "Publish", "Index"]
        )
        expect(steps.locator("p:visible")).to_have_text([
            "Every two minutes, check verified lab entries for paper candidates.",
            "Independently check the claim, proof and scope.",
            "Check prior work and decide whether to draft or merge.",
            "Verify all proofs in Lean and independently audit their meaning.",
            "The lead agent publishes the verified version and checks the public copy.",
            "Record verified results for the next round.",
        ])
        expect(page.locator("#paper-cycle ol")).to_have_count(1)
        expect(page.locator("#branch-total")).to_have_text("1")
        expect(page.locator("#branch-hold")).to_have_text("1")
        expect(page.locator("#branch-release")).to_have_text("0")
        gate = page.locator("#paper-branch[data-transfer]")
        transfers = page.locator("#flow-publication [data-transfer]")
        expect(gate).to_have_count(0)
        expect(transfers).to_have_count(0)
        # A read of an existing result can happen well after admission.
        self.papers["last_intake"] = at
        self.report["lean"]["totals"]["verified"] = 0
        page.clock.run_for(1100)
        expect(gate).to_have_count(0)
        self.report["lean"]["totals"]["verified"] = 1
        self.papers["transfers"] = dict(collect=at, verify=at-120, index=at)
        page.clock.run_for(1100)
        expect(gate).to_have_count(1)
        expect(transfers).to_have_count(1)
        expect(transfers).to_have_attribute("data-stage", "collect")
        for width in (1280, 921, 390, 320):
            page.set_viewport_size(dict(width=width, height=844))
            self.assertTrue(steps.evaluate_all("""nodes => nodes.every((el,i) => {
                const rect = el.getBoundingClientRect()
                const previous = nodes[i-1]?.getBoundingClientRect()
                return rect.left>=0 && rect.right<=innerWidth &&
                  (!previous || previous.right<rect.left || previous.bottom<rect.top)
            })"""), width)
            self.assertNotEqual(transfers.evaluate("el => getComputedStyle(el,'::before').animationName"), "none")
        page.emulate_media(reduced_motion="reduce")
        self.assertEqual(gate.evaluate("el => getComputedStyle(el,'::after').animationName"), "none")
        self.assertEqual(transfers.evaluate("el => getComputedStyle(el,'::before').animationName"), "none")
        self.report["flow"]["at"] -= 61
        page.clock.run_for(1100)
        expect(gate).to_have_count(0)
        expect(transfers).to_have_count(1)
        page.clock.fast_forward(16000)
        expect(gate).to_have_count(0)
        expect(transfers).to_have_count(0)

    def test_screen_and_review_have_independent_capacity(self):
        self.load_flow()
        self.report["pools"]["screener"] = {"active": 1, "limit": 3}
        self.report["pools"]["reviewer"]["active"] = 2
        self.page.clock.run_for(1100)
        expect = pool_ui.expect
        seats = self.page.locator("#pools-workers b")
        expect(seats).to_have_text(["0 / 3", "1 / 3", "9 / 10", "2 / 3"])
        expect(self.page.locator("#flow-screen-label")).to_contain_text("Screener")
        expect(self.page.locator("#flow-roles")).to_contain_text("独立")
        self.report["flow"]["stages"]["screen"] = 0
        self.report["pools"]["screener"]["active"] = 0
        self.page.clock.run_for(1100)
        expect(seats).to_have_text(["0 / 3", "0 / 3", "9 / 10", "2 / 3"])
        expect(self.page.locator("#flow-screen")).to_have_attribute("data-mode", "idle")
        expect(self.page.locator("#flow-review")).to_have_attribute(
            "data-mode", "working"
        )

    def test_live_counts_and_endpoint_activity(self):
        self.load_flow()
        expect = pool_ui.expect
        self.assertEqual(
            self.nodes.evaluate_all("rows => rows.map(row => row.id)"),
            ["flow-" + stage for stage in STAGES],
        )
        expect(self.page.locator("#flow-screen strong")).to_have_text("1 项执行中")
        expect(self.page.locator("#flow-latest")).to_contain_text("筛题完成")
        expect(self.page.locator("#flow-exceptions")).to_contain_text("推导退回")
        expect(self.page.locator("#flow-research")).to_have_attribute(
            "data-error", "退回"
        )
        expect(self.page.locator("#flow-review strong")).to_contain_text("2")
        expect(self.page.locator("#flow-review small")).to_contain_text("8")
        expect(self.page.locator("#flow-ready strong")).to_contain_text("22")
        expect(self.page.locator("#flow-ready")).to_have_attribute("data-mode", "stock")
        expect(self.page.locator("#flow-cloud")).to_have_attribute("data-mode", "idle")
        expect(self.page.locator("#flow-cloud small")).to_contain_text("8")
        expect(self.page.locator("#flow-knowledge strong")).to_contain_text("11")
        expect(self.page.locator("#lean-active")).to_have_text("2 / 2")
        expect(self.page.locator("#flow-retained")).to_contain_text("2")
        expect(self.page.locator("#flow-research[data-transfer]")).to_have_count(1)
        expect(self.page.locator("#flow-formalize[data-transfer]")).to_have_count(0)
        expect(self.page.locator("#flow-screen[data-transfer]")).to_have_count(1)
        self.report["flow"]["stages"]["cloud"] = 3
        self.report["flow"]["stages"]["screen"] = 0
        self.report["pools"]["reviewer"]["active"] = 2
        self.page.clock.run_for(1100)
        expect(self.page.locator("#flow-screen")).to_have_attribute("data-mode", "idle")
        expect(self.page.locator("#flow-cloud strong")).to_have_text("3 项编译中")
        expect(self.page.locator("#flow-cloud small")).to_have_text("待云端确认 5 项")
        self.report["flow"]["at"] += 18
        self.page.clock.fast_forward(16000)
        expect(self.page.locator("#flow-map [data-transfer]")).to_have_count(5)

    def test_samples_on_demand_are_read_only_and_survive_refresh(self):
        expect = pool_ui.expect
        page = self.page
        requests = []
        answer = "<img src=x onerror=alert(1)>\n" + "x" * 160

        def samples(route):
            stage = parse_qs(urlsplit(route.request.url).query)["stage"][0]
            requests.append((route.request.method, stage))
            at = self.report["updated"]
            route.fulfill(
                json=dict(
                    stage=stage,
                    samples=[
                        dict(
                            id="fee100",
                            at=at,
                            fields=[
                                dict(label="问题", text=f"{stage} 的题面"),
                                dict(label="回答", text=answer),
                            ],
                        ),
                        dict(
                            id="fee101",
                            at=at - 1,
                            fields=[dict(label="问题", text="第二个问题")],
                        ),
                    ],
                )
            )

        page.route("**/api/research-pools/samples?*", samples)
        self.load_flow()
        self.assertEqual(requests, [])
        dialog = page.get_by_role("dialog")
        for stage in STAGES:
            button = page.locator(f"#flow-{stage} button")
            if stage == "research":
                page.set_viewport_size(dict(width=320, height=844))
                button.press("Enter")
            else:
                button.click()
            expect(dialog).to_be_visible()
            expect(dialog.get_by_text(f"{stage} 的题面")).to_be_visible()
            expect(dialog.get_by_text(answer)).to_be_visible()
            expect(dialog.locator("img")).to_have_count(0)
            if stage == "research":
                dialog.locator("summary").nth(1).click()
                expect(dialog.get_by_text("第二个问题")).to_be_visible()
                self.assertTrue(
                    dialog.evaluate("""el =>
                    el.getBoundingClientRect().width <= innerWidth &&
                    el.scrollWidth <= el.clientWidth""")
                )
                self.report["flow"]["stages"]["research"] = 7
                page.clock.run_for(1100)
                expect(page.locator("#flow-research strong")).to_contain_text("7 项")
                expect(dialog.get_by_text("第二个问题")).to_be_visible()
                page.keyboard.press("Escape")
                expect(button).to_be_focused()
            else:
                dialog.get_by_role("button", name="关闭").click()
            expect(dialog).to_be_hidden()
        self.assertEqual(requests, [("GET", stage) for stage in STAGES])
        self.assertTrue(all(r.method == "GET" for r in self.pool_requests))

    def test_samples_distinguish_loading_empty_and_failed_reads(self):
        self.load_flow()
        expect = pool_ui.expect
        page = self.page
        pending = []
        page.route(
            "**/api/research-pools/samples?*", lambda route: pending.append(route)
        )
        status = page.locator("#samples-status")
        for stage, code, message in (
            ("knowledge", 200, "暂无"),
            ("audit", 503, "失败"),
        ):
            with page.expect_request("**/api/research-pools/samples?*"):
                page.locator(f"#flow-{stage} button").click()
            expect(status).to_contain_text("正在读取")
            pending.pop().fulfill(status=code, json=dict(stage=stage, samples=[]))
            expect(status).to_contain_text(message)
            expect(page.locator("#samples-list details")).to_have_count(0)
            page.keyboard.press("Escape")

    def test_packets_require_both_endpoints_even_with_recent_handoffs(self):
        self.load_flow()

        def edges():
            return self.page.locator("#flow-map li[data-transfer]").evaluate_all(
                "nodes => nodes.map(n => n.id.slice(5))"
            )

        self.assertEqual(
            edges(), ["candidates", "screen", "ready", "research", "review"]
        )
        flow = self.report["flow"]
        flow["events"] = []
        self.report["queue"].update(screen=0, ready=0)
        flow["stages"].update(thinker=1, review=0)
        self.page.clock.run_for(1100)
        pool_ui.expect(self.page.locator("#flow-map li[data-transfer]")).to_have_count(
            0
        )
        self.assertEqual(edges(), [])
        flow["stages"].update(review=1, cloud=1)
        self.page.clock.run_for(1100)
        pool_ui.expect(self.page.locator("#flow-map li[data-transfer]")).to_have_count(
            4
        )
        self.assertEqual(edges(), ["research", "review", "formalize", "cloud"])
        flow["events"] = [{"stage": "review", "outcome": "done", "at": flow["at"]}]
        flow["stages"]["formalize"] = 0
        self.page.clock.run_for(1100)
        pool_ui.expect(self.page.locator("#flow-map li[data-transfer]")).to_have_count(
            2
        )
        self.assertEqual(edges(), ["research", "cloud"])
        self.report["lean"]["state"] = "paused"
        self.page.clock.run_for(1100)
        pool_ui.expect(self.page.locator("#flow-map li[data-transfer]")).to_have_count(
            1
        )
        self.assertEqual(edges(), ["research"])

    def test_stop_leaves_lean_independent(self):
        self.load_flow()
        expect = pool_ui.expect
        self.report.update(state="paused", reason="等待授权")
        self.toggle.click()
        expect(self.toggle).to_have_accessible_name("启动自动研究")
        expect(self.page.locator("#flow-screen")).to_have_attribute(
            "data-mode", "paused"
        )
        expect(self.page.locator("#flow-screen[data-transfer]")).to_have_count(0)
        expect(self.page.locator("#flow-formalize")).to_have_attribute(
            "data-mode", "working"
        )
        self.report.update(state="running", reason="")
        self.toggle.click()
        expect(self.page.locator("#flow-screen")).to_have_attribute(
            "data-mode", "working"
        )
        self.assertEqual(
            [r.post_data_json for r in self.pool_requests if r.method == "POST"],
            [{"action": "stop"}, {"action": "start"}],
        )

    def test_missing_stages_and_unavailable_endpoint(self):
        expect = pool_ui.expect
        expect(self.page.locator("#flow-screen strong")).to_contain_text("未知")
        self.load_flow()
        self.report["flow"]["stages"]["cloud"] = None
        self.page.clock.run_for(1100)
        expect(self.page.locator("#flow-cloud")).to_have_attribute(
            "data-mode", "unknown"
        )
        expect(self.page.locator("#flow-cloud strong")).to_contain_text("未知")
        self.report["flow"]["at"] -= 61
        self.page.clock.run_for(1100)
        expect(self.page.locator("#flow-note")).to_contain_text("已过期")
        expect(self.page.locator("#flow-map li[data-mode=unknown]")).to_have_count(
            len(STAGES)
        )
        expect(self.page.locator("#pools-queue")).to_be_visible()
        self.code = 503
        self.page.clock.run_for(1100)
        expect(self.page.locator("#flow-map li[data-mode=unknown]")).to_have_count(
            len(STAGES)
        )
        expect(self.page.locator("#flow-map [data-transfer]")).to_have_count(0)

    def test_arrow_geometry_and_motion_preference(self):
        self.load_flow()
        for width in (1280, 801, 390, 320):
            with self.subTest(width=width):
                self.page.set_viewport_size({"width": width, "height": 844})
                self.assertTrue(
                    self.page.evaluate(
                        "document.documentElement.scrollWidth <= innerWidth"
                    )
                )
                # The arrow is a clipped horizontal bar, rotated towards the next
                # node. Desktop closes the loop upwards; phones use a side rail.
                edges = self.nodes.evaluate_all("""nodes => nodes.map((node,i) => {
                  const arrow = getComputedStyle(node, '::after')
                  const start = node.getBoundingClientRect()
                  const end = nodes[(i+1) % nodes.length].getBoundingClientRect()
                  const dx = end.left + end.width/2 - start.left - start.width/2
                  const dy = end.top + end.height/2 - start.top - start.height/2
                  const matrix = new DOMMatrix(arrow.transform)
                  return {
                    clipped: Array.from(node.querySelectorAll('button, button > *')).some(child => {
                      const text = child.getBoundingClientRect()
                      return text.left < start.left - 1 || text.right > start.right + 1
                    }),
                    visible: arrow.display !== 'none' && arrow.content !== 'none' && parseFloat(arrow.width) > 0,
                    heading: (matrix.a*dx + matrix.b*dy) / Math.hypot(dx,dy),
                    overlap: Math.abs(dx) < (start.width+end.width)/2 && Math.abs(dy) < (start.height+end.height)/2,
                    animation: arrow.animationName
                  }
                })""")
                self.assertEqual(len(edges), len(STAGES))
                for name, edge in zip(STAGES, edges):
                    self.assertFalse(edge["overlap"] or edge["clipped"], name)
                    if name == "knowledge" and width <= 800:
                        self.assertTrue(
                            self.page.locator("#flow-map").evaluate("""el =>
                            getComputedStyle(el, '::before').borderLeftStyle === 'dashed' &&
                            parseFloat(getComputedStyle(el, '::after').borderTopWidth) > 0""")
                        )
                    else:
                        self.assertTrue(edge["visible"], name)
                        self.assertGreater(edge["heading"], 0.99, name)
                self.assertNotEqual(edges[2]["animation"], "none")
                self.assertEqual(edges[0]["animation"], "none")
        self.page.emulate_media(reduced_motion="reduce")
        self.assertTrue(
            self.nodes.evaluate_all("""nodes => nodes.every(node =>
            getComputedStyle(node, '::after').animationName === 'none')""")
        )
        pool_ui.expect(self.page.locator("#flow-screen[data-transfer]")).to_have_count(
            1
        )
