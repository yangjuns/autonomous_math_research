"""Isolated frozen grants, streaming telemetry and receipts. Never send API requests."""
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import model_calls, shift
from lab.store import Store, digest, encode
from tools import separation_protocol as protocol, separation_status as status
from tools.capacity_review import assess


RATE = status.RATE
ANSWER = dict(claim="未决", proof="合成私稿不得返回", limit="仅作测试")
USAGE = dict(input_tokens=100, output_tokens=20, cached_tokens=40, cache_write_tokens=30,
             cost_nusd=30 * RATE.input_nusd + 20 * RATE.output_nusd + 40 * RATE.cached_nusd
             + 30 * RATE.cache_write_nusd)


class SeparationStatus(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.proof = self.lab / "proof.json"
        self.enterContext(patch.object(status.mission, "PROOF", self.proof))
        funding.save(self.proof, dict(reviews=[dict(at="2026-12-16T02:18:32-08:00")]))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("remote I/O")))
        self.enterContext(patch("tools.astra_access.read_key", side_effect=AssertionError("credential access")))
        self.assertIsNone(status.summary(100))
        self.issue("separation.json", protocol.TOPICS, 18_000_000_000)

    def issue(self, pointer, questions, cap):
        envelope = dict(start=100, end=2300, cap_nusd=40_000_000_000)
        self.plan = dict(questions=list(questions), start=100, expires=2100,
                         shift=envelope,
                         proof_scope=dict(protocol.SCOPE, reviewed_at="2026-12-16T02:18:32-08:00"),
                         workers=protocol.WORKERS, max_calls=2 * len(questions), bound=RATE.bound, cap=cap,
                         service_tier="default", tools=[], destination="https://api.openai.com/v1/responses",
                         provider=asdict(RATE), store=False, reasoning_effort="max")
        self.key = digest(encode(self.plan))
        funding.save(self.lab / "shift-budget.json", dict(envelope, claims={"funding/" + self.key: cap}))
        self.folder = self.lab / "funding" / self.key
        self.tick = 101
        self.store = s = Store(self.folder / "trial", clock=lambda: self.tick)
        self.addCleanup(s.db.close)
        self.pointer = self.lab / pointer
        self.receipt = dict(key=self.key, approved_by="fixture", time=101, expires=2100, state="approved",
                            cap=self.plan["cap"], automatic=True, auto_start=True,
                            exclusive_limit_usd=budget_policy.LIMIT_USD, authorized_usd=self.plan["cap"] / 1e9)
        funding.save(self.folder / "plan.json", self.plan)
        funding.save(self.folder / "decision.json", self.receipt)
        funding.save(s.root / "budget.json", dict(total_nusd=self.plan["cap"], daily_nusd=self.plan["cap"],
                                                  per_job_nusd=RATE.bound))
        self.slots = [s.put(dict(grant=self.key, slot=i)) for i in range(self.plan["workers"])]
        self.cohort = s.put(dict(workers=protocol.WORKERS, plans=[dict(plan=p) for p in self.slots],
                                 purpose=model_calls.INDEPENDENT_BATCH))
        s.freeze("separation-v1", dict(decision=self.receipt, cohort=self.cohort))
        (self.folder / "timing").mkdir()
        funding.save(self.pointer, self.key)

    def start(self, i, at, stage="draft", *, slot=0, grant=None, draft=ANSWER, sent=True):
        self.tick = at
        question = self.plan["questions"][i]
        op = digest(encode(["separation-v1", question, stage]))
        body = protocol.body(question, draft if stage == "audit" else None)
        proof = dict(request_sha256=digest(body), grant=grant or self.key)
        turn = self.store.sql("SELECT count(*) FROM model_calls").fetchone()[0] + 1
        campaign = model_calls.Campaign(self.slots[slot], self.plan["cap"], "independent", None,
                                        turn, 1, self.plan["max_calls"], 0, self.cohort)
        model_calls.reserve(self.store, op, self.store.put(proof), RATE, campaign=campaign)
        if sent:
            self.timing(op, at=at, state="sent", sent_ms=0, ms=0)
        return op

    def timing(self, op, **fields):
        funding.save(self.folder / "timing" / op, fields)

    def finish(self, op, at, **changes):
        self.tick = at
        result = dict(model=RATE.model, usage=USAGE, text=encode(ANSWER).decode())
        model_calls.settle(self.store, op, dict(result, **changes), USAGE["cost_nusd"])

    def independent(self):
        self.issue("separation-independent.json", protocol.INDEPENDENT, 15_000_000_000)

    def test_review_change_stops_dispatch_and_keeps_receipts(self):
        self.independent()
        self.assertIsNone(status.summary(101)["first_sent"])
        self.finish(self.start(1, 102), 103)
        self.assertEqual(status.summary(104)["state"], "ready")
        funding.save(self.proof, dict(reviews=[dict(at="2026-12-16T05:30:00-08:00")]))
        state = status.summary(105)
        self.assertEqual((state["state"], state["first_sent"], state["drafts"]), ("stopped", 102, 1))
        self.assertEqual(state["spent"], USAGE["cost_nusd"] / 1e9)

    def test_ten_independent_drafts_and_immediate_audit_before_first_receipt(self):
        self.independent()
        # Queue order is immaterial. The question at index zero starts last.
        drafts = {i: self.start(i, 102 + pos, slot=i) for pos, i in enumerate([*range(1, 10), 0])}
        before = status.summary(112)
        self.assertEqual(before["first_sent"], 102)
        self.assertIs(before["independent"], True)
        self.assertEqual((before["total"], before["drafts"], before["reviews"]), (10, 0, 0))
        self.assertEqual((before["state"], before["active"], before["peak"]), ("active", 10, 10))
        self.assertEqual(before["stages"], {"draft": 10, "audit": 0})
        self.assertEqual((before["held"], before["reserved"]), (0, 10 * RATE.bound / 1e9))

        self.finish(drafts[6], 113)
        review = self.start(6, 113, "audit", slot=6)
        during = status.summary(114)
        self.assertEqual((during["drafts"], during["active"], during["peak"]), (1, 10, 10))
        self.assertEqual(during["stages"], {"draft": 9, "audit": 1})
        self.finish(review, 115)
        self.finish(drafts[0], 116)
        after = status.summary(117)
        self.assertEqual((after["drafts"], after["reviews"], after["active"], after["peak"]), (2, 1, 8, 10))

    def test_paid_first_truncation_leaves_other_independent_questions_running(self):
        self.independent()
        first = self.start(0, 102)
        other = self.start(1, 103, slot=1)
        self.timing(first, at=102, sent_ms=0, headers_ms=10, ms=2000, status=200,
                    state="response.incomplete", terminal="response.incomplete", incomplete_reason="max_output_tokens")
        self.tick = 104
        model_calls.settle(self.store, first, dict(model=RATE.model, usage=USAGE, error="invalid answer"),
                           USAGE["cost_nusd"])
        result = status.summary(105)
        self.assertEqual((result["state"], result["active"], result["failed"], result["held"]),
                         ("active", 1, 1, 0))
        self.assertEqual((result["drafts"], result["spent"], result["reserved"]),
                         (0, USAGE["cost_nusd"] / 1e9, RATE.bound / 1e9))
        self.finish(other, 106)
        self.finish(self.start(1, 107, "audit"), 108)
        self.start(2, 109)
        result = status.summary(110)
        self.assertEqual((result["state"], result["drafts"], result["reviews"], result["failed"]),
                         ("active", 1, 1, 1))
        self.assertEqual([c["state"] for c in result["calls"]], ["failed", "success", "success", "inflight"])

    def test_independent_billing_breach_still_stops_dispatch(self):
        self.independent()
        first = self.start(0, 102)
        self.start(5, 103, slot=1)
        self.tick = 104
        model_calls.settle(self.store, first, dict(error="transport"), None, True)
        result = status.summary(105)
        self.assertEqual((result["state"], result["active"], result["failed"], result["held"]),
                         ("stopped", 1, 0, 1))
        self.assertEqual(result["reserved"], 2 * RATE.bound / 1e9)

    def test_independent_review_still_requires_its_own_draft_receipt(self):
        self.independent()
        self.finish(self.start(2, 102), 104)
        self.start(5, 105, slot=1)
        self.start(5, 106, "audit")
        self.assertEqual(status.summary(107), {"state": "unknown"})

    def test_oversized_draft_does_not_occupy_or_request_an_impossible_review(self):
        self.independent()
        draft = dict(ANSWER, proof="示" * 2000)
        with self.assertRaises(ValueError):
            protocol.body(protocol.INDEPENDENT[0], draft)
        self.finish(self.start(0, 102), 103, text=encode(draft).decode())
        result = status.summary(104)
        self.assertEqual((result["state"], result["spent"], result["reserved"]),
                         ("ready", USAGE["cost_nusd"] / 1e9, 0))
        self.assertEqual((result["drafts"], result["inadmissible"], result["failed"]), (1, 1, 0))
        advice = assess(104, result, {"plans": 0}, None)
        self.assertEqual(advice["reason"], "api_headroom")
        self.assertIn("最多再并行 9 路", advice["action"])
        for i in range(1, 10):
            at = 105 + 3 * i
            self.finish(self.start(i, at), at + 1)
            self.finish(self.start(i, at + 1, "audit"), at + 2)
        closed = status.summary(135)
        self.assertEqual((closed["state"], closed["drafts"], closed["reviews"], closed["inadmissible"]),
                         ("stopped", 10, 9, 1))
        self.assertEqual((len(closed["calls"]), closed["spent"], closed["reserved"]),
                         (19, 19 * USAGE["cost_nusd"] / 1e9, 0))
        self.assertEqual(assess(135, closed, {"plans": 0}, None)["reason"], "api_stopped")

    def test_independent_pointer_does_not_inherit_the_previous_batch(self):
        self.issue("separation-next.json", protocol.TOPICS[1:], 17_000_000_000)
        self.start(0, 102)
        self.assertIs(status.summary(103)["independent"], False)
        funding.save(self.lab / "separation-independent.json", self.key)
        self.assertEqual(status.summary(103), {"state": "unknown"})
        self.independent()
        result = status.summary(103)
        self.assertEqual((result["total"], result["active"], result["reserved"]), (10, 0, 0))
        self.assertEqual(result["calls"], [])

    def test_one_batch_streaming_handoff_costs_and_disclosure(self):
        self.issue("separation-next.json", protocol.TOPICS[1:], 17_000_000_000)
        self.assertEqual(status.summary(102)["state"], "ready")
        first = self.start(0, 104)
        self.finish(first, 110)
        review = self.start(0, 110, "audit")
        other = self.start(1, 111, slot=1)
        self.timing(other, at=111, state="response.created", ms=500, sent_ms=250, headers_ms=350, status=200)
        report = status.summary(112)
        self.assertEqual((report["state"], report["stages"]), ("active", dict(draft=1, audit=1)))
        self.assertEqual((report["drafts"], report["reviews"], report["active"]), (1, 0, 2))
        self.assertEqual((report["at"], report["peak"]), (111.5, 2))
        self.assertEqual((report["spent"], report["reserved"]), (USAGE["cost_nusd"] / 1e9, 2 * RATE.bound / 1e9))
        self.assertEqual([c["state"] for c in report["calls"]], ["success", "inflight", "inflight"])
        self.assertEqual(report["calls"][-1]["transport"], "streaming")
        for secret in (self.key, ANSWER["proof"], self.plan["questions"][0], other, str(self.lab)):
            self.assertNotIn(secret, str(report))
        self.finish(review, 113)
        self.finish(other, 114)
        self.finish(self.start(1, 115, "audit"), 116)
        for i in range(2, 11):
            self.finish(self.start(i, 113 + i * 2), 114 + i * 2)
            self.finish(self.start(i, 114 + i * 2, "audit"), 115 + i * 2)
        result = status.summary(2400)
        self.assertEqual((result["state"], result["total"], result["drafts"], result["reviews"]), ("done", 11, 11, 11))
        self.assertEqual((result["spent"], result["reserved"]), (22 * USAGE["cost_nusd"] / 1e9, 0))
        self.assertEqual((result["at"], result["peak"], result["active"]), (135, 2, 0))

    def test_new_pointer_cannot_relabel_or_fall_back_to_active_legacy_calls(self):
        self.start(0, 105)
        self.assertEqual(status.summary(106)["active"], 1)
        new = self.lab / "separation-next.json"
        funding.save(new, self.key)
        self.assertEqual(status.summary(106), {"state": "unknown"})
        funding.save(new, "broken")
        self.assertEqual(status.summary(106), {"state": "unknown"})
        self.issue(new.name, protocol.TOPICS[1:], 17_000_000_000)
        report = status.summary(106)
        self.assertEqual((report["total"], report["active"], report["reserved"]), (11, 0, 0))

    def test_transport_refresh_during_patrol_uses_only_observed_earlier_events(self):
        op = self.start(0, 110)
        self.timing(op, at=110, state="data", ms=2100, sent_ms=40, headers_ms=580,
                    status=200, trace=[[0, "connecting"], [40, "sent"], [580, "headers"],
                                       [600, "response.created"], [2100, "data"]])
        self.assertEqual(status.summary(110.01)["active"], 0)
        self.assertEqual(status.summary(110.10)["calls"][0]["transport"], "sent")
        cut = status.summary(111)
        self.assertEqual((cut["active"], cut["held"], cut["peak"]), (1, 0, 1))
        self.assertEqual(cut["calls"][0]["last"], 110.6)
        self.timing(op, at=110, state="data", ms=2100, sent_ms=40, headers_ms=580,
                    status=200, trace=[[2100, "data"]])
        self.assertEqual(status.summary(111)["active"], 0)

    def test_pair_timings_use_matching_topics_and_observed_sends_only(self):
        self.issue("separation-certificates.json", protocol.CERTIFICATES, 15_000_000_000)
        a, b = self.start(0, 110), self.start(1, 111, slot=1)
        self.finish(b, 114)
        audit = self.start(1, 115, "audit", slot=1)
        self.finish(a, 117)
        self.finish(audit, 119)
        report = status.summary(120)
        self.assertTrue(report["certificates"])
        self.assertEqual(report["latency"], {
            "draft": dict(n=2, median_ms=5000), "handoff": dict(n=1, median_ms=1000),
            "audit": dict(n=1, median_ms=4000), "pair": dict(n=1, median_ms=8000)})

    def test_only_observed_sends_count_and_expiry_is_not_an_end_receipt(self):
        op = self.start(0, 110, sent=False)
        for event in (None, dict(state="connecting", ms=1), dict(state="sent", ms=0, sent_ms=1),
                      dict(state="sent", ms=3000, sent_ms=3000), dict(state="timeout", ms=10, sent_ms=5),
                      dict(state="sent", ms=10, sent_ms=5, terminal="error"),
                      dict(state="headers", status=401, ms=10, headers_ms=10, sent_ms=5)):
            if event:
                self.timing(op, at=110, **event)
            result = status.summary(111)
            self.assertEqual((result["active"], result["held"], result["peak"]), (0, 1, 0))
            self.assertEqual(result["reserved"], RATE.bound / 1e9)
            if not event or event["state"] == "connecting":
                self.assertEqual(result["state"], "ready")
        self.timing(op, at=110, state="sent", ms=500, sent_ms=500)
        self.assertEqual(status.summary(111)["active"], 1)
        stale = status.summary(110 + RATE.timeout)
        self.assertEqual((stale["state"], stale["active"], stale["held"], stale["peak"]), ("stopped", 0, 1, 0))
        self.assertEqual(model_calls.balance(self.store)["reserved_nusd"], RATE.bound)

    def test_overlapping_reservations_do_not_inflate_peak(self):
        self.finish(self.start(0, 103), 107)
        first = self.start(1, 110)
        second = self.start(2, 111, slot=1)
        self.timing(second, at=111, state="sent", sent_ms=3000, ms=3000)
        self.finish(first, 114)
        result = status.summary(115)
        self.assertEqual((result["active"], result["peak"]), (1, 1))

    def test_stop_flags_preserve_live_count_and_unsettled_failures_preserve_reservation(self):
        op = self.start(0, 110)
        flag = self.lab / "STOP"
        flag.touch()
        self.assertEqual(status.summary(111)["state"], "stopped")
        flag.unlink()
        self.store.pause(True)
        self.assertEqual(status.summary(111)["state"], "stopped")
        self.assertEqual(status.summary(111)["active"], 1)
        self.store.pause(False)
        self.tick = 115
        model_calls.settle(self.store, op, dict(error="transport"), None, True)
        result = status.summary(117)
        self.assertEqual((result["state"], result["active"], result["held"]), ("stopped", 0, 1))
        self.assertEqual((result["at"], result["spent"], result["reserved"]), (115, 0, RATE.bound / 1e9))
        self.tick = 500
        model_calls.reconcile(self.store, op, 8000, "合成费用凭证")
        result = status.summary(501)
        self.assertEqual((result["at"], result["spent"], result["reserved"]), (500, 8000 / 1e9, 0))
        self.assertEqual((result["calls"][0]["end"], result["failed"]), (115, 1))

    def test_early_cutoff_stops_new_work_without_dropping_a_valid_send(self):
        cutoff = self.plan["expires"] - RATE.timeout
        self.start(0, cutoff - 5)
        self.assertEqual(status.summary(cutoff - 1)["state"], "active")
        result = status.summary(cutoff)
        self.assertEqual((result["state"], result["active"]), ("stopped", 1))

    def test_changed_allowance_does_not_hide_settled_receipts(self):
        self.finish(self.start(0, 101), 105)
        funding.save(self.lab / "shift-budget.json", dict(self.plan["shift"], claims={}))
        report = status.summary(106)
        self.assertEqual((report["state"], report["drafts"], report["spent"]),
                         ("stopped", 1, USAGE["cost_nusd"] / 1e9))

    def test_same_seat_cannot_cover_two_simultaneous_calls(self):
        self.finish(self.start(0, 101), 105)
        self.start(1, 106)
        other = self.start(2, 107, slot=1)
        self.store.sql("UPDATE cohort_leases SET plan=? WHERE operation=?", (self.slots[0], other))
        self.store.sql("UPDATE history SET direction=? WHERE attempt=?", ("research " + self.slots[0], other))
        self.store.sql("UPDATE research_attempts SET plan=? WHERE operation=?", (self.slots[0], other))
        self.assertEqual(status.summary(108), {"state": "unknown"})

    def test_corrupt_result_never_produces_an_auditable_draft(self):
        self.finish(self.start(0, 101), 105)
        result, = self.store.sql("SELECT result FROM model_calls").fetchone()
        funding.save(self.store.root / "objects" / result, dict(model=RATE.model, usage=USAGE, text="{}"))
        report = status.summary(106)
        self.assertEqual((report["state"], report["failed"], report["drafts"]), ("stopped", 1, 0))

    def test_dispatch_cannot_be_dated_before_the_first_draft_arrives(self):
        self.finish(self.start(0, 101), 105)
        self.start(1, 104)
        self.assertEqual(status.summary(106), {"state": "unknown"})

    def test_paid_bad_result_stops_only_that_branch_except_the_first_draft(self):
        self.finish(self.start(0, 101), 105)
        self.finish(self.start(1, 106), 107, text="{}")
        summary = status.summary(108)
        self.assertEqual((summary["state"], summary["failed"], summary["drafts"]), ("ready", 1, 1))
        self.assertEqual(summary["spent"], 2 * USAGE["cost_nusd"] / 1e9)
        self.start(1, 109, "audit")
        self.assertEqual(status.summary(111), {"state": "unknown"})

    def test_usage_is_repriced_and_missing_cost_evidence_cannot_open_other_branches(self):
        self.finish(self.start(0, 104), 106, usage=dict(USAGE, cached_tokens=0))
        result = status.summary(108)
        self.assertEqual((result["state"], result["failed"], result["drafts"]), ("stopped", 1, 0))
        self.start(1, 110)
        self.assertEqual(status.summary(112), {"state": "unknown"})

    def test_request_must_bind_the_verified_draft_from_this_grant(self):
        self.finish(self.start(0, 110), 111)
        self.start(0, 112, "audit", draft=dict(ANSWER, claim="另一个回答"))
        self.assertEqual(status.summary(113), {"state": "unknown"})

    def test_prior_grant_proof_is_never_counted(self):
        self.start(0, 110, grant="a" * 64)
        self.assertEqual(status.summary(112), {"state": "unknown"})

    def test_lifecycle_and_frozen_receipt_required(self):
        self.start(0, 110)
        self.assertEqual(status.summary(109), {"state": "unknown"})
        self.store.sql("UPDATE cohort_leases SET plan=?", (self.slots[1],))
        self.assertEqual(status.summary(112)["active"], 0)
        self.store.sql("UPDATE cohort_leases SET plan=?", (self.slots[0],))
        self.store.sql("UPDATE history SET actor='other'")
        self.assertEqual(status.summary(112), {"state": "unknown"})
        self.store.sql("UPDATE history SET actor=?", (RATE.model,))
        self.assertEqual(status.summary(112)["active"], 1)
        funding.save(self.folder / "decision.json", dict(self.receipt, time=102))
        self.assertEqual(status.summary(112), {"state": "unknown"})
        funding.save(self.folder / "decision.json", self.receipt)
        self.store.sql("UPDATE claims SET current=0")
        self.assertEqual(status.summary(112), {"state": "unknown"})

    def test_absent_bad_and_indirect_pointers_are_distinct(self):
        funding.save(self.folder / "plan.json", dict(self.plan, store=True))
        self.assertEqual(status.summary(110), {"state": "unknown"})
        self.pointer.unlink()
        self.assertIsNone(status.summary(110))
        self.pointer.symlink_to(self.lab / "missing")
        self.assertEqual(status.summary(110), {"state": "unknown"})
