"""Offline tests. Synthetic usage only, without credentials, network or grants."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from lab.store import digest, encode
from tools import billing_review as bills


class BillingReview(unittest.TestCase):
    def setUp(self):
        lab = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(bills.shift, "LAB", lab))
        self.root = lab / "funding" / "test" / "trial"
        (self.root.parent / "timing").mkdir(parents=True)
        self.plan = dict(cap=20 * 10**9, lanes=[], questions=[])
        self.report = dict(calls=[], active=0, state="done", held=0, skipped=0, failed=0,
                           reviews=0, total=0, rejected=0, inadmissible=0, latency={})
        self.ledger = {}
        self.results = {}
        self.enterContext(patch.object(bills.status.analysis_status, "_object",
                                       side_effect=lambda root, key: self.results[key]))
        self.trace = dict(status=200, terminal="response.incomplete", state="response.incomplete",
                          incomplete_reason="max_output_tokens", at=1, sent_ms=1, headers_ms=2,
                          ms=1000, trace=[[1000, "response.incomplete"]])
        self.enterContext(patch.object(bills.status, "_read", return_value=self.trace))

    def add(self, stage, state, end, length=None):
        op = str(len(self.ledger))
        (self.root.parent / "timing" / op).touch()
        rate = bills.status.RATE
        length = rate.max_tokens if length is None else length
        cost = rate.input_nusd + rate.output_nusd * length
        result = dict(model=rate.model, usage=dict(
            input_tokens=1, cached_tokens=0, cache_write_tokens=0, output_tokens=length, cost_nusd=cost))
        self.results[op] = result
        tag = digest(encode([str(self.root.relative_to(bills.shift.LAB)), op]))[:10]
        self.report["calls"].append(dict(id=tag, state=state, stage=bills.status.STAGES[stage]))
        if state == "failed":
            self.report["failed"] += 1
            result["error"] = "invalid answer"
        if stage == "audit" and state == "success":
            self.report["reviews"] += 1
        if stage == "draft":
            self.report["total"] += 1
        if state == "held":
            cost = None
            self.report["held"] += 1
        self.ledger[op] = dict(id=op, result=op, cost=cost, evidence=op, bound=rate.bound,
                               start=0, finished=end, settled=end, breach=0, matched=True,
                               outcome="invalid answer" if state == "failed" else "success", terminal=1)
        return cost

    def summarize(self):
        self.report.update(spent=sum(row["cost"] or 0 for row in self.ledger.values()) / 1e9,
                           reserved=self.report["held"] * bills.status.RATE.bound / 1e9)
        return bills._summarize(self.root, self.plan, self.ledger, self.report)

    def test_draft_cluster_only_within_one_order_and_60_seconds(self):
        cost = self.add("draft", "failed", 100)
        self.add("draft", "failed", 40)
        self.add("audit", "failed", 56)
        self.assertIsNone(self.summarize()["cluster_at"])
        self.add("draft", "failed", 80)
        row = self.summarize()
        self.assertEqual((row["draft_truncated"], row["audit_truncated"]), (3, 1))
        self.assertEqual((row["draft_truncated_nusd"], row["audit_truncated_nusd"]), (3*cost, cost))
        self.assertEqual(row["truncated_nusd"], cost * 4)
        self.assertEqual(row["cluster_at"], 100)
        self.assertIsNone(row["spent_per_pair_nusd"])
        self.assertIsNone(bills._cluster([39, 80, 100]))

    def test_single_step_counts_only_its_own_settled_fees(self):
        plan = dict(lanes=["a", "b", "a", "c"], questions=["q1", "q2", "q3", "q4"])
        ledger = {digest(encode([bills.status.grant.GRANT, q, stage])): dict(cost=cost)
                  for q in plan["questions"] for stage, cost in [("draft", 7), ("audit", 11)]}
        ledger[digest(encode([bills.status.grant.GRANT, "q2", "audit"]))]["cost"] = None
        self.assertEqual(bills._single_step(plan, ledger, set(ledger)),
                         dict(draft_nusd=14, audit_nusd=11, questions=2, pairs=1,
                              paired_nusd=18, hypothetical_batch_discount_nusd=9))
        failed = digest(encode([bills.status.grant.GRANT, "q4", "audit"]))
        row = bills._single_step(plan, ledger, set(ledger) - {failed})
        self.assertEqual((row["pairs"], row["hypothetical_batch_discount_nusd"]), (0, 0))
        self.assertEqual(row["audit_nusd"], 11)

    def test_partial_usage_and_success_at_limit_do_not_count_as_truncation(self):
        self.trace["incomplete_reason"] = "content_filter"
        cost = self.add("draft", "success", 10)
        cost += self.add("audit", "success", 12, 100)
        cost += self.add("draft", "failed", 15, bills.status.RATE.max_tokens - 1)
        self.add("draft", "held", 18)
        row = self.summarize()
        self.assertEqual(row["reserved_nusd"], bills.status.RATE.bound)
        self.assertEqual(row["spent_nusd"], cost)
        self.assertEqual(row["truncated_nusd"], 0)
        self.assertEqual(row["spent_per_pair_nusd"], cost)

    def test_require_exact_terminal_and_matching_charge(self):
        self.add("draft", "failed", 20)
        for field, value in (("status", 429), ("state", "response.completed"), ("terminal", None),
                             ("at", 20), ("headers_ms", 1001), ("trace", [[1000, "response.completed"]])):
            with self.subTest(field=field), patch.dict(self.trace, {field: value}):
                with self.assertRaises(ValueError):
                    self.summarize()
        self.ledger["0"]["cost"] += 1
        with self.assertRaises(ValueError):
            self.summarize()

    def test_racing_settlement_rejected(self):
        self.add("draft", "success", 10)
        self.summarize()
        with patch.object(bills.status, "_read", return_value="a"*64), \
                patch.object(bills.status, "_approval", return_value=(self.root, self.plan, {})), \
                patch.object(bills.status, "_report", return_value=self.report), \
                patch.object(bills.status, "_ledger", side_effect=[(self.ledger,), ({},)]):
            with self.assertRaises(ValueError):
                bills.review("pointer", 100)

    def test_advisory_for_identical_context_only_and_missing_data_is_unknown(self):
        studies = [SimpleNamespace(pointer=str(i), context="context"+str(i)) for i in range(6)]
        with patch.object(bills.status.grant.agenda, "STUDIES", studies), \
                patch.object(bills.status.pursuit, "config", return_value=(10,4)), \
                patch.object(bills, "_possible_cluster", return_value=True), \
                patch.object(bills, "review") as review:
            review.return_value = dict(cluster_at=100, draft_truncated=3,
                                       audit_truncated=0, truncated_nusd=1990000000)
            self.assertIsNone(bills.candidate_notice("other", 200))
            review.assert_not_called()
            self.assertIn("1.990000", bills.candidate_notice("context1", 200))
            review.reset_mock()
            with patch.object(bills.time, "monotonic", side_effect=[1, 1.26]):
                self.assertIn("不完整", bills.candidate_notice("context1", 200))
                review.assert_not_called()
            review.side_effect = ValueError("unverified")
            report = bills.summary(200)
            self.assertEqual((review.call_count, report["unavailable"]), (4, 4))
            self.assertIsNone(report["attention"])
            self.assertEqual(report["recent"][0], {"state": "unknown"})

    def test_cost_floor_only_screens_out_impossible_clusters(self):
        floor = bills.status.RATE.output_nusd * bills.status.RATE.max_tokens
        for charges, possible in [([floor, floor, None, floor-1], False), ([floor]*3, True)]:
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE model_calls(cost INTEGER)")
            db.executemany("INSERT INTO model_calls VALUES (?)", [(x,) for x in charges])
            with patch.object(bills.status, "_read", return_value="a"*64), \
                    patch.object(bills.status.review_integrity, "_ledger", return_value=closing(db)):
                self.assertEqual(bills._possible_cluster("pointer"), possible)


if __name__ == "__main__":
    unittest.main()
