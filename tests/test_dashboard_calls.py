"""Exercise the dashboard against temporary ledgers without dispatching requests."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import urlopen

import monitor
from lab import history, model_calls
from lab.store import Store
from tools import call_status


class DashboardCalls(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory()))
        self.now = 1_790_000_000

    def store(self, name=""):
        s = Store(self.lab / name, clock=lambda: self.now)
        self.addCleanup(s.db.close)
        caps = dict(per_job_nusd=100, daily_nusd=1000, total_nusd=1000)
        (s.root / "budget.json").write_text(json.dumps(caps))
        return s

    def reserve(self, s, op, model, cohort=None):
        rate = SimpleNamespace(model=model, timeout=30, bound=100, max_tokens=10)
        campaign = None
        if cohort:
            campaign = model_calls.Campaign(op, 100, "review", None, 1, 1, 1, 0, cohort)
        inputs = s.put(dict(prompt="private-request"))
        model_calls.reserve(s, op, inputs, rate, campaign=campaign)

    def test_workflow_return_keeps_one_interval_and_hides_private_fields(self):
        s = self.store()
        history.start(s, "local", "verify", "local-input", actor="local-worker")
        start = self.now
        self.reserve(s, "private-operation", "model-z")
        self.now += 3
        live = call_status.snapshot(self.lab, now=self.now)
        self.assertEqual((live["time"], live["unavailable"]), (self.now, 0))
        self.assertEqual(live["models"], ["model-z"])
        call, = live["calls"]
        self.assertEqual((call["model"], call["start"], call["end"], call["state"]),
                         ("model-z", start, None, "inflight"))
        self.assertIsInstance(call["id"], str)
        self.assertTrue(call["id"])
        model_calls.settle(s, "private-operation", dict(text="private-answer"), 7)
        returned = call_status.snapshot(self.lab, now=self.now + 1)
        done, = returned["calls"]
        self.assertEqual((done["id"], done["state"], done["start"], done["end"]),
                         (call["id"], "success", start, self.now))
        inputs, result = s.sql("SELECT inputs, result FROM model_calls").fetchone()
        payload = json.dumps([live, returned])
        for secret in ("private-operation", "private-request", "private-answer",
                       str(self.lab), inputs, result):
            self.assertNotIn(secret, payload)

    def test_cohort_counts_distinct_calls_and_separates_held_from_failed(self):
        s = self.store("astra-cohort")
        plans = [{"plan": name} for name in ("first", "second", "third")]
        cohort = s.put(dict(workers=3, plans=plans))
        for plan in plans:
            self.reserve(s, plan["plan"], "model-a", cohort)
        self.now += 5
        model_calls.settle(s, "first", {"error": "failed"}, None)
        model_calls.settle(s, "second", {"error": "failed"}, 0)
        report = call_status.snapshot(self.lab, now=self.now + 1)
        self.assertEqual(report["models"], ["model-a"])
        self.assertEqual(len({c["id"] for c in report["calls"]}), 3)
        self.assertCountEqual([(c["state"], c["end"]) for c in report["calls"]],
                              [("held", self.now), ("failed", self.now), ("inflight", None)])

    def test_expired_reservation_is_held_without_changing_the_ledger(self):
        s = self.store()
        self.reserve(s, "abandoned", "model-a")
        expiry = history.config(s)["expiry"]
        expired, = call_status.snapshot(self.lab, now=expiry + 1)["calls"]
        self.assertEqual(expired["state"], "held")
        # The workflow lease includes a 30-second grace period for settlement.
        self.assertIn(expired["end"], (expiry - 30, expiry))
        self.assertEqual(history.config(s)["lease"], "abandoned")
        self.assertEqual(model_calls.balance(s)["reserved_nusd"], 100)

    def test_window_uses_overlap_and_keeps_inactive_model_names(self):
        s = self.store()
        cutoff = self.now + 4
        self.reserve(s, "old", "model-z")
        self.now += 1
        model_calls.settle(s, "old", {"error": "failed"}, None)
        self.now += 1
        self.reserve(s, "overlap", "model-a")
        self.now += 4
        model_calls.settle(s, "overlap", {}, 2)
        self.now = cutoff + 86400
        # Late billing changes model_calls.settled, not the time the request returned.
        model_calls.reconcile(s, "old", 1, "private-receipt")
        self.reserve(self.store("astra-new"), "new", "model-b")
        report = call_status.snapshot(self.lab, now=self.now)
        self.assertEqual(report["models"], ["model-a", "model-b", "model-z"])
        self.assertCountEqual([(c["model"], c["state"]) for c in report["calls"]],
                              [("model-a", "success"), ("model-b", "inflight")])

    def test_duplicate_and_corrupt_sources_leave_one_healthy_call(self):
        self.reserve(self.store(), "valid", "model-a")
        alias = self.lab / "astra-alias"
        alias.mkdir()
        (alias / "lab.db").hardlink_to(self.lab / "lab.db")
        corrupt = self.lab / "astra-private-folder"
        corrupt.mkdir()
        (corrupt / "lab.db").write_bytes(b"invalid ledger")
        report = call_status.snapshot(self.lab, now=self.now)
        self.assertEqual(report["unavailable"], 1)
        self.assertEqual([c["model"] for c in report["calls"]], ["model-a"])
        self.assertNotIn(corrupt.name, json.dumps(report))

    def test_calls_route_delivers_uncached_json_without_control_token(self):
        expected = dict(time=self.now, unavailable=0, models=[], calls=[])
        server = self.enterContext(monitor.ThreadingHTTPServer(("127.0.0.1", 0), monitor.Handler))
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/calls"
        with (
            patch.object(call_status, "snapshot", return_value=expected),
            urlopen(url, timeout=2) as response,
        ):
            self.assertEqual(response.headers.get_content_type(), "application/json")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertIsNone(response.headers.get("X-Lab-Token"))
            self.assertEqual(json.load(response), expected)
