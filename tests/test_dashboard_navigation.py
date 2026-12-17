import json
import unittest
from html.parser import HTMLParser
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import urlopen

import monitor


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.ids = []
        self.links = []
        self.assets = []
        self.in_nav = False
        self.feed(monitor.dashboard_page(path).decode())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "nav":
            self.in_nav = True
        if self.in_nav and tag == "a":
            self.links.append(attrs["href"])
        if tag == "script" and "src" in attrs:
            self.assets.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.assets.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag == "nav":
            self.in_nav = False


class DashboardNavigation(unittest.TestCase):
    def test_new_template_fields_do_not_leak_on_any_page(self):
        for route in monitor.PAGES:
            with self.subTest(route=route), patch.object(
                monitor.Path, "read_text", side_effect=["<p>{{ new-label }}</p>", ""]
            ), patch.object(monitor, "snapshot", side_effect=OSError):
                self.assertEqual(monitor.dashboard_page(route).decode(), "<p>—</p>")

    def test_home_with_older_data_and_unavailable_ledger(self):
        # Simulate a process that still knows only the original proof fields.
        old = {"display": {"proof-progress": "0%", "proof-finding": "A < B & C"}}
        with patch.object(monitor, "proof_snapshot", return_value=old), \
             patch.object(monitor, "snapshot", side_effect=OSError):
            page = monitor.dashboard_page("/").decode()
        self.assertNotIn("{{", page)
        self.assertIn('id="proof-progress">0%<', page)
        self.assertIn('id="proof-finding">A &lt; B &amp; C<', page)
        self.assertIn('id="proof-speed">—<', page)
        self.assertIn('id="proof-days">—<', page)
        self.assertIn('id="spentAll">—<', page)
        self.assertNotIn("rotate(deg)", page)

    def test_status_only_sends_proposals_awaiting_a_decision(self):
        with monitor.ThreadingHTTPServer(("127.0.0.1", 0), monitor.Handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/api/status"
                pending = {"state": "pending", "key": "new"}
                finances = {"cloud_count": 2, "cloud_estimate_usd": 0.86}
                for state in ("starting", "running", "inconclusive", "finished",
                              "failed", "declined", "expired", "stale", None):
                    old = {"state": state, "summary": "old trial"} if state else None
                    for closed, active in (("cloud", "request"), ("request", "cloud")):
                        status = {closed: old, active: pending, "finances": finances}
                        with self.subTest(state=state, closed=closed), patch.object(
                            monitor, "snapshot", return_value=status
                        ), urlopen(url, timeout=2) as response:
                            self.assertEqual(json.load(response), {
                                closed: None, active: pending, "finances": finances,
                            })
            finally:
                server.shutdown()
                thread.join()

    def test_budget_indicator_exposes_only_pending_flag(self):
        with monitor.ThreadingHTTPServer(("127.0.0.1", 0), monitor.Handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/api/budget-status"
                for state in (None, "pending", "declined", "starting", "partial", "expired", "stale"):
                    proposal = {"state": state, "title": "private"} if state else None
                    with self.subTest(state=state), patch.object(monitor.funding, "view", return_value=proposal), patch.object(monitor.cloud_trial, "view", return_value=None):
                        with urlopen(url, timeout=2) as response:
                            self.assertEqual(json.load(response), {"pending": state == "pending"})
                            self.assertIsNone(response.headers.get("X-Lab-Token"))
            finally:
                server.shutdown()
                thread.join()

    def test_home_shows_final_proof_forecast_without_secondary_rates(self):
        home = Page("/")
        self.assertNotIn("research-pace", home.ids)
        self.assertLess(home.ids.index("proof-days"), home.ids.index("budget"))
        script = (monitor.BASE / "dashboard/proof.js").read_text()
        self.assertIn("six-months", home.ids)
        self.assertIn("p.display", script)
        self.assertNotIn("budgetPerDay", script)
        self.assertNotIn("365.25", script)
        self.assertNotIn("研究路线进展", script)

    def test_shared_navigation(self):
        pages = {path: Page(path) for path in monitor.PAGES}
        home = pages["/"]
        self.assertEqual(home.links.count("/#roadmap"), 1)
        self.assertNotIn("/#budget", home.links)
        self.assertIn("budget", home.ids)
        for link in home.links:
            url = urlsplit(link)
            self.assertFalse(url.scheme or url.netloc)
            self.assertIn(url.path, pages)
            if url.fragment:
                self.assertIn(url.fragment, pages[url.path].ids)
        for path, page in pages.items():
            with self.subTest(path=path):
                self.assertEqual(page.links, home.links)
                self.assertIn("budgetBadge", page.ids)
                self.assertIn("/navigation.js", page.assets)
                self.assertEqual(len(page.ids), len(set(page.ids)))
                for asset in page.assets:
                    self.assertIn(asset, monitor.ASSETS)
                    self.assertTrue((monitor.BASE / "dashboard" / asset[1:]).is_file(), asset)

    def test_project_spending_is_separate_above_proof_estimates(self):
        home = Page("/")
        for field in ("spentAll", "heldAll", "approvedCap", "batchSpent"):
            self.assertLess(home.ids.index(field), home.ids.index("proof-progress"))
        self.assertLess(home.ids.index("remaining-cost"), home.ids.index("budget"))
        self.assertIn('href="#ledger"', monitor.dashboard_page("/").decode())
        self.assertLess(home.ids.index("ledger"), home.ids.index("costRows"))

    def test_home_only_has_proof_progress(self):
        home, research = Page("/"), Page("/research")
        for field in (
            "proof-progress", "proof-days", "proof-cost", "remaining-time",
            "remaining-cost", "observed-cost", "elapsed-proof", "daily-pace",
        ):
            self.assertIn(field, home.ids)
            self.assertNotIn(field, research.ids)
        for field in ("knowledge", "fraction", "goals-met", "percent", "experiments"):
            self.assertNotIn(field, home.ids)
            self.assertIn(field, research.ids)
        self.assertLess(research.ids.index("knowledge"), research.ids.index("map"))
        self.assertLess(research.ids.index("map"), research.ids.index("mathMetric"))
        for removed in ("days-input", "cost-input", "use-sprint", "restore", "launch", "decisionDialog"):
            self.assertNotIn(removed, home.ids)
        self.assertNotIn("<input", monitor.dashboard_page("/").decode())
        self.assertIn("directions", research.ids)
        self.assertIn("/proof.js", home.assets)
        self.assertNotIn("/app.js", home.assets)
        self.assertNotIn("/funding.js", research.assets)
