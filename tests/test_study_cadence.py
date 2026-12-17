"""Offline study timing tests. No new grants, provider traffic or dashboard writes."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import study_cadence as cadence


def call(stage, start, end, **overrides):
    item = dict(id="private-call", stage=cadence.status.STAGES[stage],
                state="success", confirmed_span=True, start=start, end=end)
    item.update(overrides)
    return item


class StudyCadence(unittest.TestCase):
    def setUp(self):
        self.studies = tuple(SimpleNamespace(pointer=f"study-{i}.json", title=f"第 {i} 批") for i in range(1, 6))
        self.keys = {s.pointer: f"private-key-{i}" for i, s in enumerate(self.studies, 1)}
        self.rows = {
            s.pointer: dict(first_sent=i * 100 + .25, at=i * 100 + 31.234, state="done",
                            total=10, drafts=10, reviews=10, active=0, failed=0, inadmissible=0,
                            peak=10, held=0, calls=(
                                [call("draft", i * 100 + .25, i * 100 + 10) for _ in range(10)]
                                + [call("audit", i * 100 + 11, i * 100 + 31.234) for _ in range(10)]),
                            latency=dict(pair=dict(median_ms=25120), handoff=dict(median_ms=71)))
            for i, s in enumerate(self.studies, 1)
        }
        self.latest = self.rows[self.studies[-1].pointer]
        self.enterContext(patch.object(cadence.agenda, "STUDIES", self.studies))
        self.enterContext(patch.object(cadence, "_finished", {}))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("network")))
        self.read = self.enterContext(patch.object(cadence.status, "_read", side_effect=lambda p: self.keys[p.name]))
        self.approved = {s.pointer: i * 100 for i, s in enumerate(self.studies, 1)}
        self.enterContext(patch.object(cadence.status, "_approval",
                                       side_effect=lambda p, k, t: (None, None, {"time": self.approved[p.name]})))
        self.report = self.enterContext(patch.object(cadence.status, "_report",
                                                   side_effect=lambda p, k, t, **kw: self.rows[p.name]))

    def test_newest_first_and_fourth_gap_use_adjacent_predecessor(self):
        data = cadence.summary(600)
        self.assertEqual(data["at"], 600)
        self.assertEqual([r["title"] for r in data["recent"]], ["第 5 批", "第 4 批", "第 3 批", "第 2 批"])
        self.assertEqual(data["recent"][0], dict(title="第 5 批", total=10, drafts=10, reviews=10, failed=0,
                                                elapsed_s=30.984, gap_s=69.016, pair_median_s=25.12,
                                                handoff_ms=71, approval_to_start_s=.25, peak=10,
                                                preapproval_s=68.766, timing=dict(draft_only_s=9.75,
                                                audit_only_s=20.234, overlap_s=0, uncovered_s=1, tail_s=0,
                                                solo_tail_s=None, solo_failed=None)))
        self.assertEqual(data["recent"][-1]["gap_s"], 69.016)
        self.assertNotIn("private", str(data))

    def test_gap_does_not_span_missing_invalid_or_overlapping_batches(self):
        self.keys.pop("study-4.json")
        self.rows.pop("study-2.json")
        self.rows["study-1.json"]["at"] = 309
        data = cadence.summary(600)["recent"]
        self.assertEqual([r["title"] for r in data], ["第 5 批", "第 3 批", "第 1 批"])
        self.assertTrue(all(r["gap_s"] is None for r in data))
        self.assertTrue(all(r["preapproval_s"] is None for r in data))
        self.assertIsNone(cadence._seconds(301, 300))

    def test_open_paused_and_unsettled_are_not_terminal_or_cached(self):
        self.latest.update(state="active", active=1, reviews=9, latency={})
        row = cadence.summary(600)["recent"][0]
        self.assertIsNone(row["elapsed_s"])
        self.assertNotIn("timing", row)
        self.assertIsNone(row["pair_median_s"])
        self.assertIsNone(row["handoff_ms"])
        self.latest.update(state="stopped", active=0, held=1)
        self.assertIsNone(cadence.summary(601)["recent"][0]["elapsed_s"])
        self.latest.update(held=0)
        self.assertIsNone(cadence.summary(602)["recent"][0]["elapsed_s"])
        self.latest.update(failed=1, drafts=9)
        self.latest["calls"][0]["state"] = "failed"
        self.latest["calls"].pop()
        row = cadence.summary(603)["recent"][0]
        self.assertEqual((row["reviews"], row["failed"], row["elapsed_s"]), (9, 1, 30.984))
        self.assertEqual(self.report.call_count, 8)

    def test_missing_first_send_keeps_counts_without_inventing_times(self):
        self.rows["study-4.json"].update(first_sent=None)
        latest, earlier = cadence.summary(600)["recent"][:2]
        self.assertIsNone(latest["gap_s"])
        self.assertIsNone(latest["preapproval_s"])
        for field in ("elapsed_s", "gap_s", "approval_to_start_s"):
            self.assertIsNone(earlier[field])

    def test_terminal_cache_isolated_and_invalidated_by_clock_or_pointer(self):
        first = cadence.summary(600)["recent"][0]
        first.update(title="private", gap_s=0)
        first["timing"]["draft_only_s"] = 9999
        self.latest["at"] += 2
        again = cadence.summary(659)["recent"][0]
        self.assertEqual((self.report.call_count, again["title"], again["elapsed_s"]), (5, "第 5 批", 30.984))
        self.assertEqual(again["timing"]["draft_only_s"], 9.75)
        self.assertEqual(cadence.summary(660)["recent"][0]["elapsed_s"], 32.984)
        self.assertEqual(self.report.call_count, 10)
        self.keys["study-5.json"] = "replacement"
        cadence.summary(661)
        self.assertEqual(self.report.call_count, 11)
        cadence.summary(650)
        self.assertEqual(self.report.call_count, 16)

    def test_changed_pointer_during_read_is_rejected(self):
        self.read.side_effect = ["first", "replacement"] + ["unchanged"] * 8
        self.assertEqual(cadence.summary(600)["recent"][0]["title"], "第 4 批")
        self.assertEqual(cadence.summary(float("nan")), dict(at=None, recent=[]))

    def test_stage_union_counts_overlaps_once_and_tail_from_first_successful_review(self):
        self.latest.update(total=3, drafts=3, reviews=2, failed=1, state="stopped", first_sent=500, at=527,
                           calls=[call("draft", 500, 510), call("draft", 501, 505), call("draft", 503, 512),
                                  call("audit", 505, 506, state="failed"),
                                  call("audit", 510, 518), call("audit", 516, 527)])
        row = cadence.summary(600)["recent"][0]
        self.assertEqual(row["timing"], dict(draft_only_s=9, audit_only_s=15, overlap_s=3,
                                             uncovered_s=0, tail_s=9, solo_tail_s=9, solo_failed=False))

    def test_boundaries_round_once_and_uncovered_has_no_inferred_activity(self):
        self.latest.update(total=2, drafts=2, reviews=2, first_sent=500, at=503.0006,
                           calls=[call("draft", 500, 500.3334), call("draft", 500.3334, 501.0008),
                                  call("audit", 500.6668, 501.1334), call("audit", 502, 503)])
        row = cadence.summary(600)["recent"][0]
        t = row["timing"]
        self.assertEqual(t, dict(draft_only_s=.667, overlap_s=.334, audit_only_s=1.132,
                                 uncovered_s=.868, tail_s=1.867, solo_tail_s=None, solo_failed=None))
        self.assertAlmostEqual(sum(t[k] for k in ("draft_only_s", "audit_only_s", "overlap_s", "uncovered_s")),
                               row["elapsed_s"])

    def test_bad_spans_and_clock_skew_never_make_a_completed_batch(self):
        original = self.latest["calls"][0]
        invalid = (dict(confirmed_span=False), dict(start=None), dict(start=float("nan")),
                   dict(start=400), dict(start=True), dict(end=499), dict(end=None), dict(end=800),
                   dict(stage="other"), dict(state="inflight"))
        for change in invalid:
            with self.subTest(change=change):
                self.latest["calls"][0] = dict(original, **change)
                row = cadence.summary(600)["recent"][0]
                self.assertNotIn("timing", row)
                self.assertIsNone(row["preapproval_s"])
                self.assertIsNone(row["elapsed_s"])

    def test_approval_overlap_and_late_approval(self):
        self.approved["study-5.json"] = 430
        latest = cadence.summary(600)["recent"][0]
        self.assertIsNone(latest["preapproval_s"])
        self.assertEqual(latest["gap_s"], 69.016)
        self.approved["study-5.json"] = 501
        latest = cadence.summary(660)["recent"][0]
        self.assertIsNone(latest["preapproval_s"])
        self.assertIsNone(latest["approval_to_start_s"])
        self.assertNotIn("timing", latest)

    def test_no_successful_review_means_no_tail_measurement(self):
        self.latest.update(state="stopped", drafts=0, reviews=0, failed=10)
        self.latest["calls"] = [call("draft", 500.25, 531.234, state="failed") for _ in range(10)]
        t = cadence.summary(600)["recent"][0]["timing"]
        self.assertIsNone(t["tail_s"])
        self.assertEqual(t["draft_only_s"], 30.984)

    def test_failed_call_is_solo_only_after_its_send_and_all_other_calls_finish(self):
        self.latest.update(total=2, state="stopped", drafts=1, reviews=1, failed=1, first_sent=500, at=525,
                           calls=[call("draft", 500, 505), call("audit", 505, 510),
                                  call("draft", 520, 525, state="failed")])
        t = cadence.summary(600)["recent"][0]["timing"]
        self.assertEqual((t["tail_s"], t["solo_tail_s"], t["solo_failed"], t["uncovered_s"]),
                         (15, 5, True, 10))
        self.latest["calls"][-1]["start"] = 503
        t = cadence.summary(660)["recent"][0]["timing"]
        self.assertEqual((t["solo_tail_s"], t["solo_failed"]), (15, True))

    def test_one_call_cannot_establish_a_solo_tail(self):
        self.latest.update(total=1, state="stopped", drafts=0, reviews=0, failed=1, first_sent=500, at=525,
                           calls=[call("draft", 500, 525, state="failed")])
        t = cadence.summary(600)["recent"][0]["timing"]
        self.assertIsNone(t["solo_tail_s"])
        self.assertIsNone(t["solo_failed"])


class ReceiptTimes(unittest.TestCase):
    def test_only_confirmed_calls_and_successful_receipts_supply_clocks(self):
        from tests import test_separation_status as fixtures
        s = fixtures.SeparationStatus()
        self.addCleanup(s.doCleanups)
        s.setUp()
        study = cadence.agenda.STUDIES[0]
        s.issue(study.pointer, study.questions, study.cap)
        report = cadence.status.summary(101)
        self.assertIsNone(report["last_receipt"])
        self.assertIsNone(report["oldest_inflight"])
        s.finish(s.start(0, 102), 103)
        live = s.start(1, 104, slot=1)
        s.timing(live, at=104, state="data", status=200, sent_ms=50, headers_ms=300, ms=900)
        missing = s.start(2, 105, slot=2, sent=False)
        s.finish(missing, 106)
        public = cadence.status.summary(107)
        self.assertEqual((public["last_receipt"], public["oldest_inflight"]), (103, 104.05))
        self.assertTrue(all("confirmed_span" not in c for c in public["calls"]))
        s.finish(live, 108, error="invalid answer")
        report = cadence.status.summary(109)
        self.assertEqual((report["last_receipt"], report["oldest_inflight"]), (103, None))
        s.finish(s.start(0, 110, "audit"), 111)
        report = cadence.status._report(s.pointer, s.key, 112, cadence=True)
        self.assertEqual(report["last_receipt"], 111)
        self.assertEqual([c["confirmed_span"] for c in report["calls"]], [True, True, False, True])
