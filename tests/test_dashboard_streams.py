"""Exercise approval and transport evidence without using a real controller."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

import funding
from lab import model_calls
from lab.store import Store, digest, encode
from tools import call_status


class StreamEvidence(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory()))
        self.start = 1_790_000_000
        rate = SimpleNamespace(model="model-X", timeout=90, bound=10, max_tokens=20)
        plan = dict(provider=vars(rate), cap=100, expires=self.start + 3600)
        key = digest(encode(plan))
        self.folder = self.lab / "funding" / key
        self.timing = self.folder / "timing"
        self.timing.mkdir(parents=True)
        receipt = dict(state="approved", time=self.start - 10, key=key, cap=100, expires=plan["expires"])
        funding.save(self.folder / "plan.json", plan)
        funding.save(self.folder / "decision.json", receipt)
        store = self.store = Store(self.folder / "trial", clock=lambda: self.start)
        self.addCleanup(store.db.close)
        funding.save(store.root / "budget.json", dict(per_job_nusd=10, daily_nusd=100, total_nusd=100))
        slots = ["first", "second"]
        cohort = store.put(dict(workers=2, plans=[dict(plan=slot) for slot in slots]))
        grant = "analysis-refill-v1"
        store.freeze(grant, dict(decision=receipt, cohort=cohort))
        self.ops = []
        for index, slot in enumerate(slots):
            op = digest(encode([grant, index, "derive"]))
            self.ops.append(op)
            campaign = model_calls.Campaign(slot, 100, "independent", None, 1, 1, 1, 0, cohort)
            model_calls.reserve(store, op, store.put({"text": "private"}), rate, campaign=campaign)

    def report(self, after=10):
        return call_status.snapshot(self.lab, now=self.start + after)

    def mark(self, index, state):
        funding.save(self.timing / self.ops[index], dict(
            at=self.start + 1, ms=2000, state=state, status=200, text="not-for-dashboard"))

    def test_unsent_reservations_never_create_live_or_historical_traffic(self):
        self.mark(0, "connecting")
        for after in (5, 90, 121):
            report = self.report(after)
            self.assertEqual(report["unavailable"], 0)
            self.assertEqual([(c["state"], c["end"]) for c in report["calls"]], [("held", None)] * 2)

    def test_stream_terminal_timeout_and_missing_lease(self):
        self.mark(0, "data")
        self.mark(1, "sent")
        live = self.report()
        self.assertEqual(live["unavailable"], 0)
        self.assertEqual({c["transport"] for c in live["calls"]}, {"streaming", "sent"})
        self.assertTrue(all(c["last"] == self.start + 3 and c["stage"] == "推导" for c in live["calls"]))
        self.assertNotIn("not-for-dashboard", json.dumps(live))
        self.mark(0, "response.completed")
        self.assertEqual(sum(c["state"] == "inflight" for c in self.report()["calls"]), 1)
        self.assertFalse(any(c["state"] == "inflight" for c in self.report(90)["calls"]))
        self.store.sql("DELETE FROM cohort_leases")
        self.assertFalse(any(c["state"] == "inflight" for c in self.report()["calls"]))

    def test_bad_timing_is_local_but_wrong_approval_invalidates_batch(self):
        self.mark(0, "response.in_progress")
        (self.timing / self.ops[1]).write_bytes(b"not json")
        partial = self.report()
        self.assertEqual(partial["unavailable"], 1)
        self.assertEqual([c["state"] for c in partial["calls"]], ["inflight"])
        path = self.folder / "decision.json"
        funding.save(path, dict(funding.read(path), cap=101))
        self.assertEqual(self.report()["calls"], [])
        self.assertEqual(self.report()["unavailable"], 1)
