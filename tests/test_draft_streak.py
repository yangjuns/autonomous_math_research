"""Replay signed draft limits using disposable SQLite stores and frozen local answers."""
from functools import partial
import unittest
from unittest.mock import patch

import funding
from lab import model_calls
from lab.store import Store, digest, encode
from tests import test_separation_status as fixtures
from tools import separation_protocol as protocol, separation_status as status, study_receipts


RATE = fixtures.RATE
TRUNCATED = dict(input_tokens=512, output_tokens=RATE.max_tokens, cached_tokens=0, cache_write_tokens=0,
                 cost_nusd=512 * RATE.input_nusd + RATE.max_tokens * RATE.output_nusd)
PRICE = TRUNCATED["cost_nusd"]


class DraftStreak(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.s = fixtures.SeparationStatus()
        self.addCleanup(self.s.doCleanups)
        self.s.setUp()

    def issue(self, suffix="auditlines", **policy):
        # Freeze a separate fixture under its own plan digest. None of the
        # pointers, allowance files, approvals or call rows come from a live grant.
        s = self.s
        study, = (item for item in status.grant.agenda.STUDIES
                  if item.name == "pursuit-x10-y4-frege-" + suffix)
        final = status.pursuit.final_review(study)
        x, y = status.pursuit.config(study)
        scope = dict(protocol.scope_for(study), reviewed_at=s.plan["proof_scope"]["reviewed_at"])
        plan = dict(s.plan, questions=list(study.questions), lanes=list(study.lanes), manifest=study.manifest,
                    proof_scope=scope, cap=study.cap, workers=x, parallel=x, depth=y,
                    rejection_policy=status.grant.ISOLATION, **policy)
        plan["max_calls"] = len(study.questions) + (len(set(study.lanes)) if final else len(study.questions))
        if final:
            plan["review_mode"] = "final"
        s.plan, s.key = plan, digest(encode(plan))
        s.pointer, s.folder = s.lab / study.pointer, s.lab / "funding" / s.key
        s.tick = 101
        s.store = Store(s.folder / "trial", clock=lambda: s.tick)
        self.addCleanup(s.store.db.close)
        s.receipt = dict(s.receipt, key=s.key, cap=study.cap, authorized_usd=study.cap / 1e9)
        funding.save(s.lab / "shift-budget.json", dict(plan["shift"], claims={"funding/" + s.key: study.cap}))
        funding.save(s.folder / "plan.json", plan)
        funding.save(s.folder / "decision.json", s.receipt)
        funding.save(s.store.root / "budget.json", dict(total_nusd=study.cap, daily_nusd=study.cap,
                                                        per_job_nusd=RATE.bound))
        s.slots = [s.store.put(dict(grant=s.key, slot=i)) for i in range(x)]
        s.cohort = s.store.put(status.grant.cohort(s.key, s.store.put, x))
        s.store.freeze(status.grant.GRANT, dict(decision=s.receipt, cohort=s.cohort))
        (s.folder / "timing").mkdir()
        funding.save(s.pointer, s.key)

    def truncate(self, index, at, slot=0):
        s = self.s
        op = s.start(index, at, slot=slot)
        s.timing(op, at=at, sent_ms=0, headers_ms=20, ms=900, status=200, state="response.incomplete",
                 terminal="response.incomplete", incomplete_reason="max_output_tokens")
        s.tick = at + 1
        model_calls.settle(s.store, op, dict(model=RATE.model, usage=TRUNCATED, error="invalid answer"), PRICE)
        return op

    def report(self):
        s = self.s
        return status._report(s.pointer, s.key, s.tick + 1, cadence=True)

    def test_two_paid_failures_end_four_step_lane_without_phantom_requests(self):
        self.issue("selected-side", draft_failure_limit=2)
        s = self.s
        first = self.truncate(0, 102)
        self.assertEqual(self.report()["skipped"], 0)
        second = self.truncate(1, 104)
        changes = s.store.db.total_changes
        r = self.report()
        self.assertEqual((r["state"], r["active"], r["held"], r["failed"]), ("stopped", 0, 0, 2))
        self.assertEqual((r["drafts"], r["reviews"], r["rejected"], r["early_finished"]), (0, 0, 0, 0))
        self.assertEqual((r["skipped"], r["skipped_indices"]), (2, [3, 4]))
        self.assertEqual((r["total"], len(r["calls"]), s.plan["max_calls"]), (4, 2, 5))
        self.assertEqual((r["spent"], r["reserved"]), (2 * PRICE / 1e9, 0))
        self.assertTrue(all(c["state"] == "failed" and c["confirmed_span"] for c in r["calls"]))
        ledger = status._ledger(s.store.root, s.receipt)[0]
        self.assertEqual(set(ledger), {first, second})
        for row in ledger.values():
            self.assertEqual((row["cost"], row["breach"], row["outcome"]), (PRICE, 0, "invalid answer"))
            self.assertEqual(row["result"], row["evidence"])
            self.assertEqual(status.analysis_status._object(s.store.root, row["result"])["usage"], TRUNCATED)
        report, rows = study_receipts.load_study(s.pointer, now=106)
        self.assertEqual(report["spent"], r["spent"])
        from tools import request_throughput, study_queue_status
        buckets = study_queue_status._classify(s.plan["questions"], rows, report)
        lanes = s.plan["lanes"]
        grouped = study_queue_status._group(lanes, buckets, rows=rows)
        self.assertEqual(grouped[lanes[0]], ["failed", "failed", "skipped", "skipped"])
        with self.assertRaises(ValueError):
            study_queue_status._group(lanes, buckets)
        invalid = [dict(rows[0], draft_state="success"), *rows[1:]]
        with self.assertRaises(ValueError):
            study_queue_status._group(lanes, buckets, rows=invalid)
        counters, closed = request_throughput._project(
            s.pointer, s.key, 106, s.store.root, s.plan, s.receipt, True, r)
        self.assertTrue(closed)
        self.assertEqual((len(counters[0]), len(counters[1]), counters[3]), (0, 2, 0))
        self.assertEqual([row["draft_state"] for row in rows], ["failed", "failed", "skipped", "skipped"])
        self.assertTrue(all(row["audit_state"] == "unsent" and row["draft"] is row["audit"] is None
                            for row in rows))
        self.assertEqual(s.store.db.total_changes, changes)

    def test_streak_is_per_lane_and_never_cancels_a_peer(self):
        self.issue(draft_failure_limit=2)
        self.truncate(0, 102)
        self.truncate(8, 104, slot=1)
        self.assertEqual(self.report()["skipped_indices"], [])
        self.s.start(9, 106, slot=1)
        self.truncate(1, 107)
        r = self.report()
        self.assertEqual((r["state"], r["active"], r["failed"], r["skipped"]), ("active", 1, 3, 6))
        self.assertEqual(r["skipped_indices"], list(range(3, 9)))
        self.assertEqual((r["spent"], r["reserved"]), (3 * PRICE / 1e9, RATE.bound / 1e9))
        self.assertEqual(len(r["calls"]), 4)

    def test_success_resets_the_same_lane_even_before_terminal_audit(self):
        self.issue(draft_failure_limit=2)
        self.truncate(0, 102)
        self.s.finish(self.s.start(1, 104), 105)
        previous = status.pursuit.carry(fixtures.ANSWER)
        self.assertIsNotNone(previous)
        with patch.object(protocol, "body", partial(protocol.body, previous=previous)):
            self.truncate(2, 106)
        r = self.report()
        self.assertEqual((r["failed"], r["intermediate_indices"], r["skipped_indices"]), (2, [2], []))
        self.truncate(3, 108)
        self.assertEqual(self.report()["skipped_indices"], [5, 6, 7, 8])

    def test_a_third_operation_invalidates_the_cut_even_if_already_paid(self):
        self.issue(draft_failure_limit=2)
        self.truncate(0, 102)
        self.truncate(1, 104)
        self.truncate(2, 106)
        with self.assertRaises(ValueError):
            self.report()
        self.assertEqual(model_calls.balance(self.s.store)["spent_nusd"], 3 * PRICE)
        self.assertEqual(study_receipts.load_study(self.s.pointer, now=108), ({"state": "unknown"}, []))

    def test_old_eight_step_order_preserves_seven_paid_failures_and_the_eighth_send(self):
        self.issue()
        self.assertNotIn("draft_failure_limit", self.s.plan)
        for index in range(7):
            self.truncate(index, 102 + 2 * index)
        self.s.start(7, 116)
        r = self.report()
        self.assertEqual((r["failed"], r["skipped"], r["active"], len(r["calls"])), (7, 0, 1, 8))
        self.assertEqual((r["spent"], r["reserved"]), (7 * PRICE / 1e9, RATE.bound / 1e9))

    def test_unpriced_transport_is_held_and_does_not_authorize_skipping(self):
        self.issue(draft_failure_limit=2)
        self.truncate(0, 102)
        op = self.s.start(1, 104)
        self.s.tick = 105
        model_calls.settle(self.s.store, op, dict(error="transport"), None, True)
        r = self.report()
        self.assertEqual((r["state"], r["failed"], r["held"], r["skipped"]), ("stopped", 1, 1, 0))
        self.assertEqual((r["spent"], r["reserved"]), (PRICE / 1e9, RATE.bound / 1e9))

    def test_bad_payment_cannot_fabricate_a_second_valid_failure(self):
        self.issue(draft_failure_limit=2)
        self.truncate(0, 102)
        self.s.finish(self.s.start(1, 104), 105, error="invalid answer", usage=TRUNCATED)
        with self.assertRaises(ValueError):
            self.report()

    def test_threshold_is_an_exact_integer_only_in_final_mode(self):
        for suffix, value in (("rank", 2), ("auditlines", True), ("auditlines", 2.0), ("auditlines", 3)):
            with self.subTest(suffix=suffix, value=value):
                self.issue(suffix, draft_failure_limit=value)
                with self.assertRaises(ValueError):
                    self.report()
