"""Exercise the monitor during a metered call with an isolated grant and fake HTTP."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import agent_monitor as monitor
import funding
from lab import shift
from lab.providers import Provider
from tools import strong_budget


class StrongMonitorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        self.lab = self.project / ".lab"
        self.watch = self.lab / "night-watch/strong.json"
        self.watch.parent.mkdir(parents=True)
        self.shift = self.lab / "shift-budget.json"
        start = int(time.time()) - 5
        self.end = start + 3600
        funding.save(self.shift, dict(start=start, end=self.end,
                                      cap_nusd=strong_budget.CAP, claims={}))
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch("budget_policy.current", return_value={"name": "test"}))
        self.enterContext(patch.object(Provider, "credential", return_value="fake-key"))
        self.post = self.enterContext(patch.object(Provider, "post"))
        self.key = strong_budget.activate(start, self.end)
        self.folder = self.lab / "funding" / self.key
        self.op = "b" * 64
        self.job = dict(role="所长", state="running", start=time.time(),
                        subject="private-label", prompt="private-input")
        self.heartbeat()

    def heartbeat(self, *, at=None, key=None, **changes):
        jobs = {self.op: dict(self.job, **changes), "d" * 64: self.job}
        funding.save(self.watch, dict(key=key or self.key, at=time.time() if at is None else at, jobs=jobs))

    def rows(self, now=None):
        return list(monitor.strong_agents(self.project, now or time.time()))

    def dispatch(self, inspect):
        inspected = False

        def fake_post(payload, key):
            nonlocal inspected
            inspect()
            inspected = True
            raise TimeoutError

        self.post.side_effect = fake_post
        result = strong_budget.call(self.op, "private-system", "private-request")
        self.post.assert_called_once()
        self.assertTrue(inspected)
        self.assertEqual(result["state"], "held")
        self.assertEqual(self.rows(), [])

    def test_only_confirmed_in_flight_calls_are_visible_as_external(self):
        self.assertEqual(self.rows(), [])  # A running queue item alone has no lease.

        def inspect():
            for role, dept in monitor.STRONG_DEPARTMENTS.items():
                self.heartbeat(role=role)
                (agent,) = self.rows()
                self.assertEqual(agent["department"], dept)
                self.assertEqual(agent["id"], monitor.short_id(self.op))
                self.assertEqual(agent["role"], "研究任务")
                self.assertEqual(agent["office_role"], role)
                self.assertEqual(agent["location"], "external_api")
                self.assertEqual(agent["work"], "other")
                self.assertEqual(agent["state"], "running")
                self.assertIsNone(agent["end"])
                self.assertNotIn("private-", json.dumps(agent))
            with patch("funding.view", return_value=dict(questions=["old"], state="approved")):
                report = monitor.snapshot(self.project, self.project)
            self.assertEqual(len(report["agents"]), 1)
            self.assertEqual(report["batch"]["running"], 0)
            self.assertEqual(report["batch"]["unsent"], 1)
            self.assertNotIn("performance", report)

        self.dispatch(inspect)

    def test_stale_or_inconsistent_status_cannot_keep_a_request_live(self):
        def inspect():
            now = time.time()
            for state in ("queued", "done", "held", "failed", "blocked"):
                self.heartbeat(state=state)
                self.assertEqual(self.rows(), [])
            self.heartbeat(role="private-unknown")
            self.assertEqual(self.rows(), [])
            self.heartbeat(start=now + 20)
            self.assertEqual(self.rows(), [])
            self.heartbeat(key="c" * 64)
            self.assertEqual(self.rows(), [])
            self.heartbeat(at=now)
            self.assertEqual(len(self.rows(now + 59)), 1)
            self.assertEqual(self.rows(now + 60), [])
            self.assertEqual(self.rows(now - 1), [])
            self.heartbeat(at=now + 500)
            self.assertEqual(self.rows(now + 500), [])  # Expired lease.
            self.heartbeat(at=self.end)
            self.assertEqual(self.rows(self.end), [])

        self.dispatch(inspect)

    def test_approval_must_match_ledger_and_shift(self):
        def inspect():
            receipt = self.folder / "decision.json"
            saved = funding.read(receipt)
            for changes in (dict(state="declined"), dict(key="a" * 64), dict(cap=5),
                            dict(approved_by="changed"), dict(auto_start=False)):
                funding.save(receipt, dict(saved, **changes))
                self.assertEqual(self.rows(), [])
            funding.save(receipt, saved)
            self.assertEqual(len(self.rows()), 1)
            data = funding.read(self.shift)
            funding.save(self.shift, dict(data, claims={"funding/" + self.key: 1}))
            self.assertEqual(self.rows(), [])

        self.dispatch(inspect)
