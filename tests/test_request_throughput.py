"""Synthetic local grant ledgers. No credentials, API calls or production data."""
import json
import unittest
from unittest.mock import patch

import funding
from lab import model_calls
from lab.store import encode
from tests import test_separation_status as fixtures
from tools import request_throughput as throughput


class RequestThroughputTest(unittest.TestCase):
    def setUp(self):
        self.s = fixtures.SeparationStatus()
        self.addCleanup(self.s.doCleanups)
        self.s.setUp()
        self.enterContext(patch.object(throughput, "_closed", {}))

    def summary(self, now):
        data = throughput.summary(self.s.lab, now)
        self.assertEqual(set(data), {"at", "pairs", "failed", "ready", "average",
                                     "busy_average", "busy_s", "unavailable"})
        json.dumps(data, allow_nan=False)
        return data

    def test_history_and_live_independent_calls_use_sent_instants_and_window_average(self):
        s = self.s
        s.finish(s.start(0, 102), 104)
        s.finish(s.start(0, 105, "audit"), 110)
        self.assertEqual(self.summary(111)["ready"], 0)  # Initial proof gate is not independent.
        s.independent()
        first = s.start(0, 108)
        active = s.start(1, 110, slot=1)
        s.timing(active, at=110, state="data", ms=750, sent_ms=500, headers_ms=650, status=200)
        s.finish(first, 112)
        s.finish(s.start(0, 112, "audit"), 115)
        data = self.summary(116)
        # Coverage [102,104) and [105,116). Work totals 2 + 5 + 4 + 5.5 + 3.
        self.assertEqual(data, dict(at=116, pairs=2, failed=0, ready=8, average=19.5 / 3600,
                                    busy_average=19.5 / 13, busy_s=13, unavailable=0))
        for private in (s.key, active, fixtures.ANSWER["proof"], s.plan["questions"][0], str(s.lab)):
            self.assertNotIn(private, str(data))

    def test_first_dispatch_excludes_reservations_and_respects_all_stop_conditions(self):
        s = self.s
        s.independent()
        self.assertEqual(self.summary(102), dict(at=102, pairs=0, failed=0, ready=10, average=0,
                                                busy_average=None, busy_s=0, unavailable=0))
        s.start(0, 103, sent=False)
        data = self.summary(104)
        self.assertEqual((data["ready"], data["busy_s"], data["average"]), (9, 0, 0))
        (s.lab / "STOP").touch()
        self.assertEqual(self.summary(104)["ready"], 0)
        (s.lab / "STOP").unlink()
        s.store.sql("UPDATE control SET paused=1")
        self.assertEqual(self.summary(105)["ready"], 0)
        s.store.sql("UPDATE control SET paused=0")
        self.assertEqual(self.summary(106)["ready"], 9)
        self.assertEqual(self.summary(1200)["ready"], 0)
        funding.save(s.proof, dict(reviews=[dict(at="2026-12-16T05:30:00-08:00")]))
        self.assertEqual(self.summary(107)["ready"], 0)
        funding.save(s.proof, dict(reviews=[dict(at="2026-12-16T02:18:32-08:00")]))
        (s.lab / "shift-budget.json").unlink()
        self.assertEqual(self.summary(108)["ready"], 0)

    def test_paid_truncation_and_inadmissible_review_are_not_completed_pairs(self):
        s = self.s
        s.independent()
        s.finish(s.start(0, 102), 104, error="invalid answer")
        draft = dict(fixtures.ANSWER, proof="示" * 2000)
        s.finish(s.start(1, 105), 106, text=encode(draft).decode())
        s.finish(s.start(2, 107), 108)
        s.finish(s.start(2, 108, "audit"), 109, error="invalid answer")
        data = self.summary(110)
        self.assertEqual((data["pairs"], data["failed"], data["ready"], data["busy_s"]), (0, 2, 7, 5))

    def test_held_error_only_counts_as_failure_after_actual_settlement(self):
        s = self.s
        s.independent()
        op = s.start(0, 102)
        s.tick = 105
        model_calls.settle(s.store, op, dict(error="interrupted"), None, True)
        data = self.summary(108)
        self.assertEqual((data["pairs"], data["failed"], data["ready"], data["busy_s"]), (0, 0, 0, 3))
        s.tick = 3707
        model_calls.reconcile(s.store, op, 1, "synthetic receipt")
        data = self.summary(3708)
        self.assertEqual((data["failed"], data["busy_s"], data["average"]), (1, 0, 0))
        self.assertEqual(self.summary(7307)["failed"], 0)

    def test_completed_pair_uses_audit_end_and_cached_intervals_are_reclipped(self):
        s = self.s
        # Only one deployed grant in this fixture, so a closed read can be counted exactly.
        s.pointer.unlink()
        study = next(item for item in throughput.status.grant.agenda.STUDIES if len(item.questions) == 1)
        s.issue(study.pointer, study.questions, study.cap)
        s.finish(s.start(0, 102), 104)
        s.finish(s.start(0, 104, "audit"), 108)
        with patch.object(throughput.status, "_report", wraps=throughput.status._report) as report:
            for now, pairs, seconds in ((3704, 1, 4), (3705.25, 1, 2.75), (3708, 0, 0)):
                data = self.summary(now)
                self.assertEqual((data["pairs"], data["busy_s"], data["average"]),
                                 (pairs, seconds, seconds / 3600))
            self.assertEqual(report.call_count, 1)
        funding.save(s.folder / "decision.json", dict(s.receipt, state="revoked"))
        self.assertUnknown(self.summary(3708.5))

    def assertUnknown(self, data):
        self.assertGreater(data["unavailable"], 0)
        for name in ("pairs", "ready", "failed", "busy_s", "average", "busy_average"):
            self.assertIsNone(data[name])

    def test_missing_send_cannot_turn_a_reservation_into_an_accepted_pair(self):
        s = self.s
        s.independent()
        s.finish(s.start(0, 102, sent=False), 105)
        s.finish(s.start(0, 106, "audit"), 109)
        self.assertUnknown(self.summary(110))

    def test_missing_or_inconsistent_sources_cannot_produce_a_false_zero(self):
        s = self.s
        for now in (False, float("inf"), float("nan"), -1):
            self.assertUnknown(self.summary(now))
        old = s.pointer
        old.unlink()
        self.assertUnknown(self.summary(102))
        # Unrelated model histories cannot supply research receipts.
        self.assertUnknown(throughput.summary(s.lab / "funding", 102))
        s.independent()
        self.assertEqual(self.summary(103)["ready"], 10)
        funding.save(old, s.key)
        self.assertUnknown(self.summary(104))
        old.unlink()
        funding.save(s.pointer, "invalid")
        self.assertUnknown(self.summary(105))
