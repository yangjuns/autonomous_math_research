"""Receipt-bound scheduling examples only. Never contact a provider."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lab.store import digest, encode
from tools import throughput_replay as replay


def pair(seconds, handoff=0):
    return replay.Chain(seconds, seconds - handoff, 0, 2, "pair")


class ReplaySchedules(unittest.TestCase):
    def test_fifo_reuses_slots_across_batches_without_exceeding_ten(self):
        first = [pair(10)] + [pair(1)] * 9
        result = replay._compare([first, [pair(3), pair(3)]])
        self.assertEqual((result["pairs"], result["calls"], result["busy_s"]), (12, 24, 25))
        self.assertEqual(result["grouped"], dict(elapsed_s=13, utilization_pct=19.23))
        self.assertEqual(result["refill"], dict(elapsed_s=10, utilization_pct=25))
        self.assertEqual(result["saved_s"], 3)
        full = replay._compare([[pair(1)] * 10, [pair(1)] * 10])
        self.assertEqual(full["refill"], dict(elapsed_s=2, utilization_pct=100))

    def test_handoff_delays_same_question_without_claiming_api_usage(self):
        result = replay._compare([[pair(11, 1)], [pair(5)]])
        self.assertEqual((result["busy_s"], result["handoff_s"]), (15, 1))
        self.assertEqual(result["grouped"], dict(elapsed_s=16, utilization_pct=9.38))
        self.assertEqual(result["refill"], dict(elapsed_s=11, utilization_pct=13.64))

    def test_fifo_gain_is_not_necessarily_the_optimistic_bound(self):
        result = replay._compare([[pair(1)] * 10, [pair(10)]])
        self.assertEqual(result["saved_s"], 0)
        self.assertEqual(result["saving_upper_bound_s"], 1)

    def test_failed_long_call_still_constrains_both_schedules(self):
        failed = replay.Chain(400, 400, 400, 1, "failed")
        result = replay._compare([[failed, pair(80)], [pair(75)]])
        self.assertEqual((result["pairs"], result["calls"], result["failed"]), (2, 5, 1))
        self.assertEqual(result["failed_busy_s"], 400)
        self.assertEqual(result["busy_s"], 555)
        self.assertEqual(result["grouped"]["elapsed_s"], 475)
        self.assertEqual(result["refill"]["elapsed_s"], 400)


class ReplayEvidence(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("network")))
        self.studies = tuple(SimpleNamespace(pointer=f"study-{i}.json", questions=(f"private-{i}",))
                             for i in range(6))
        self.enterContext(patch.object(replay.agenda, "STUDIES", self.studies))
        self.read = self.enterContext(patch.object(replay.status, "_read", side_effect=lambda p: p.name))
        self.ledger = {}
        for i, study in enumerate(self.studies):
            t = 100 * i + 10
            self.ledger[study.pointer] = dict(
                state="done", active=0, held=0, drafts=1, reviews=1, failed=0, inadmissible=0, total=1,
                calls=[self.call(study, 0, "audit", t+4, t+6+i), self.call(study, 0, "draft", t, t+3)])
        self.report = self.enterContext(patch.object(replay.status, "_report",
                                                   side_effect=lambda p, k, t, **kw: self.ledger[p.name]))
        self.latest = self.ledger[self.studies[-1].pointer]

    @staticmethod
    def call(study, index, stage, start, end):
        op = digest(encode([replay.status.grant.GRANT, study.questions[index], stage]))
        tag = digest(encode([f"funding/{study.pointer}/trial", op]))[:10]
        return dict(id=tag, stage=replay.status.STAGES[stage], start=start, end=end, confirmed_span=True,
                    state="success")

    def test_newest_four_no_historical_gaps_or_private_identifiers(self):
        before = deepcopy(self.ledger)
        result = replay.summary(600)
        self.assertEqual((result["batches"], result["pairs"], self.report.call_count), (4, 4, 4))
        self.assertEqual(result["grouped"]["elapsed_s"], 8 + 9 + 10 + 11)
        self.assertEqual(result["refill"]["elapsed_s"], 11)
        self.assertEqual(result["handoff_s"], 4)
        self.assertEqual(self.ledger, before)
        self.assertNotIn("private", str(result))
        self.assertNotIn(self.studies[-1].pointer, str(result))
        self.assertIn("跨题依赖", result["assumption"])

    def test_signed_identity_handles_interleaved_drafts_and_failed_audit(self):
        study = SimpleNamespace(pointer="example", questions=("private A", "private B", "private C"))
        calls = [self.call(study, 1, "audit", 15, 18), self.call(study, 0, "draft", 12, 20),
                 self.call(study, 1, "draft", 11, 13), self.call(study, 0, "audit", 21, 22),
                 self.call(study, 2, "draft", 13, 18)]
        calls[0]["state"] = "failed"
        report = dict(total=3, drafts=3, reviews=1, failed=1, inadmissible=1, calls=calls)
        chains = replay._chains(study, study.pointer, report, 50)
        self.assertEqual(chains, [pair(10, 1), replay.Chain(7, 5, 3, 2, "failed"),
                                  replay.Chain(5, 5, 0, 1, "inadmissible")])

    def test_unsettled_and_unconfirmed_or_mispaired_spans_are_excluded(self):
        self.ledger["study-4.json"].update(state="stopped", held=1, reviews=0)
        self.ledger["study-3.json"].update(state="active", active=1, reviews=0)
        original = self.latest["calls"][0]
        for change in (dict(id="not-linked"), dict(id=self.latest["calls"][1]["id"]),
                       dict(start=511), dict(end=700), dict(confirmed_span=False),
                       dict(stage="unknown"), dict(state="inflight")):
            with self.subTest(change=change):
                self.latest["calls"][0] = dict(original, **change)
                result = replay.summary(600)
                self.assertEqual((result["skipped_open"], result["skipped_unverified"]), (2, 1))
                self.assertEqual(result["batches"], 3)

    def test_changed_pointer_and_no_usable_sample(self):
        self.read.side_effect = [item for _ in self.studies for item in ("a", "b")]
        result = replay.summary(600)
        self.assertEqual((result["batches"], result["skipped_unverified"]), (0, 6))
        for key in ("grouped", "refill", "saved_s", "saving_upper_bound_s"):
            self.assertIsNone(result[key])
        with self.assertRaises(ValueError):
            replay.summary(float("nan"))


class IsolatedLedger(unittest.TestCase):
    def test_real_signed_fixture_keeps_paid_failure_and_never_reissues(self):
        from tests import test_separation_status as fixtures
        s = fixtures.SeparationStatus()
        self.addCleanup(s.doCleanups)
        s.setUp()
        study = replay.agenda.STUDIES[0]
        s.issue(study.pointer, study.questions, study.cap)
        s.finish(s.start(0, 102), 115, error="invalid answer")
        for i in range(1, 10):
            t = 120 + 10 * i
            s.finish(s.start(i, t), t+3)
            s.finish(s.start(i, t+4, "audit"), t+7)
        changes = s.store.db.total_changes
        result = replay.summary(300)
        self.assertEqual(s.store.db.total_changes, changes)
        self.assertEqual((result["questions"], result["pairs"], result["failed"], result["calls"]),
                         (10, 9, 1, 19))
        self.assertEqual((result["busy_s"], result["failed_busy_s"], result["handoff_s"]), (67, 13, 9))
        self.assertEqual(result["refill"], result["grouped"])
        self.assertEqual(result["refill"]["elapsed_s"], 13)
