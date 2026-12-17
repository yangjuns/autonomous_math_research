"""Synthetic grants, receipts and leases only. No credentials or network calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import model_calls, shift
from lab.store import Store, digest, encode
from tools import analysis_grant as grant, analysis_status as status


QUESTION = "测试私稿仅用于合成回执验证，不能显示在监控页。"


class AnalysisStatus(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(budget_policy, "current", return_value={"name": "fixture"}))
        self.enterContext(patch("time.time", return_value=101))
        for module, name in ((grant.astra_access, "read_key"), (grant.study, "_request")):
            self.enterContext(patch.object(module, name, side_effect=AssertionError("real access")))
        self.assertIsNone(status.summary(101))
        funding.save(self.lab / "shift-budget.json", dict(start=100, end=2100, claims={}, cap_nusd=grant.CAP))
        self.key = grant.activate(101, 2100)
        self.folder = self.lab / "funding" / self.key
        self.tick = 101
        self.store = Store(self.folder / "trial", clock=lambda: self.tick)
        self.addCleanup(self.store.db.close)
        self.cohort = self.store.read(self.store.claim(grant.GRANT)["spec"])["cohort"]

    def start(self, i, stage, at):
        self.tick = at
        s = self.store
        op = grant.operation(i, stage)
        s.db.create_function("analysis_questions_operation", 0, lambda: op)
        proof = dict(request_sha256=digest(grant._body(i, stage, self.folder)), grant=self.key)
        model_calls.reserve(s, op, s.put(proof), grant.RATE, campaign=grant._campaign(s, self.cohort))
        return op

    def finish(self, op, at, **changes):
        self.tick = at
        answer = dict(claim=QUESTION, proof="私有", limit="模拟")
        receipt = dict(model=grant.RATE.model, usage={"cost_nusd": 2000}, text=encode(answer).decode())
        model_calls.settle(self.store, op, dict(receipt, **changes), 2000)

    def test_stages_one_snapshot_and_no_disclosure(self):
        first = self.start(0, "propose", 105)
        second = self.start(1, "propose", 107)
        self.finish(first, 109)
        self.finish(second, 110)
        (self.folder / "admission").mkdir()
        admission = self.folder / "admission" / grant.protocol.fingerprint(QUESTION)
        funding.save(admission, dict(i=0, grant=self.key))
        self.finish(self.start(0, "derive", 110), 116)
        self.start(0, "verify", 118)
        with patch.object(grant.protocol, "result", side_effect=AssertionError("extra SQL read")):
            report = status.summary(120)
        self.assertEqual([report[s]["done"] for s in status.STAGES], [2, 1, 0])
        self.assertEqual(report["verify"]["active"], 1)
        one, two = report["proposers"]
        self.assertEqual((one["number"], one["shard"], two["number"], two["shard"]), (1, 1, 2, 2))
        self.assertEqual(one["downstream"]["derive"]["done"], 1)
        self.assertEqual(one["downstream"]["verify"]["active"], 1)
        self.assertEqual(sum(sum(s.values()) for s in two["downstream"].values()), 0)
        self.assertEqual((report["peak"], report["active"], report["at"]), (2, 1, 118))
        self.assertEqual((report["spent"], report["reserved"]), (6000 / 1e9, grant.RATE.bound / 1e9))
        self.assertNotIn("queue", report)
        self.assertNotIn(QUESTION, str(report))
        self.assertNotIn(self.key, str(report))
        funding.save(self.folder / "queue-state.json", dict(ready=[0], done=[0], reviewable=[0], reviewed=[], stop=False))
        self.assertEqual(status.summary(120)["queue"]["verify_waiting"], 0)
        admission.unlink()
        self.assertIsNone(status.summary(120))

    def test_held_preserves_full_reservation_and_never_claims_activity(self):
        op = self.start(0, "propose", 110)
        self.assertEqual(status.summary(111)["active"], 1)
        after = status.summary(110 + grant.RATE.timeout)
        self.assertEqual((after["active"], after["held"], after["peak"]), (0, 1, 0))
        self.tick = 111
        model_calls.settle(self.store, op, dict(error="http"), None, True)
        for now in (112, 2250):
            report = status.summary(now)
            self.assertEqual((report["active"], report["held"], report["done"]), (0, 1, 0))
            self.assertEqual(report["reserved"], grant.RATE.bound / 1e9)

    def test_paid_errors_and_bad_receipts_are_not_successes(self):
        for i, changes in enumerate([dict(error="invalid answer"), dict(model="wrong"),
                                     dict(text="{}"), dict(usage={"cost_nusd": 1})]):
            self.finish(self.start(i, "propose", 110 + i), 111 + i, **changes)
        report = status.summary(116)
        self.assertEqual((report["failed"], report["done"], report["peak"]), (4, 0, 1))
        self.assertEqual((report["spent"], report["reserved"]), (8000 / 1e9, 0))

    def test_mismatched_proof_actor_or_approval_rejected(self):
        self.start(0, "propose", 111)
        self.assertIsNone(status.summary(109))
        for statement in ("UPDATE history SET actor='other'", "UPDATE model_calls SET inputs='other'",
                          "UPDATE claims SET current=0", "UPDATE model_calls SET bound=1"):
            self.store.sql("BEGIN")
            self.store.sql(statement)
            self.store.sql("COMMIT")
            self.assertIsNone(status.summary(113))
            if "history" in statement:
                self.store.sql("UPDATE history SET actor=?", (grant.RATE.model,))
            elif "inputs" in statement:
                self.store.sql("UPDATE model_calls SET inputs=(SELECT inputs FROM history LIMIT 1)")
            elif "claims" in statement:
                self.store.sql("UPDATE claims SET current=1")
        self.store.sql("UPDATE model_calls SET bound=?", (grant.RATE.bound,))
        self.assertEqual(status.summary(113)["active"], 1)
        path = self.folder / "decision.json"
        funding.save(path, dict(funding.read(path), state="declined"))
        self.assertIsNone(status.summary(113))

    def test_queue_counts_distinct_unissued_indexes_only(self):
        path = self.folder / "queue-state.json"
        state = dict(ready=[0, 1, 2], done=[0], reviewable=[0], reviewed=[], stop=True)
        funding.save(path, state)
        self.assertEqual(status.summary(110)["queue"],
                         dict(ready=3, done=1, reviewable=1, reviewed=0,
                              derive_waiting=2, verify_waiting=1, stop=True))
        for change in (dict(ready=[120]), dict(stop=1), dict(reviewed=[False]), dict(ready=[0, 0]), dict(reviewed=[1])):
            funding.save(path, dict(state, **change))
            self.assertNotIn("queue", status.summary(111))
