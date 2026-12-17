"""Read-only metrics for signed lanes. All calls and timestamps are local fixtures."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lab.store import digest, encode
from tools import capacity_review as capacity, request_throughput as throughput, study_cadence as cadence


status = throughput.status


def batch(lanes, operations, *, intermediate=(), early=(), skipped=(), cut=(), blocked=(), state="done"):
    """Use the production operation IDs, but no database or real grant."""
    plan = dict(questions=[f"private question {i}" for i in range(len(lanes))], lanes=list(lanes),
                workers=10, parallel=10, start=100, expires=5000, max_calls=2 * len(lanes),
                bound=10, cap=1000, controller="local-fixture")
    rows, calls = {}, []
    for index, stage, result in operations:
        start = 101 + 2 * len(calls)
        op = digest(encode([status.grant.GRANT, plan["questions"][index - 1], stage]))
        tag = digest(encode(["funding/fixture/trial", op]))[:10]
        rows[op] = dict(start=start, finished=start + 1, settled=start + 1,
                        bound=10, cost=None if result == "rejected" else 3, result="fixture")
        calls.append(dict(id=tag, stage=status.STAGES[stage], state=result, start=start,
                          end=start + 1, confirmed_span=True))
    data = dict(state=state, independent=True, review_mode="final", workers=10, total=len(lanes),
                active=0, held=0, peak=1, stages=dict(draft=0, audit=0), latency={},
                calls=calls, first_sent=calls[0]["start"], at=calls[-1]["end"],
                intermediate=len(intermediate), intermediate_indices=list(intermediate),
                early_finished=len(early), concluded_indices=list(early),
                cut_short=len(cut), cut_short_indices=list(cut),
                skipped=len(skipped), skipped_indices=list(skipped),
                inadmissible=len(blocked), inadmissible_indices=list(blocked),
                drafts=sum(stage == "draft" and s == "success" for _, stage, s in operations),
                reviews=sum(stage == "audit" and s == "success" for _, stage, s in operations),
                failed=sum(s == "failed" for _, _, s in operations),
                rejected=sum(s == "rejected" for _, _, s in operations),
                rejected_audits=sum(stage == "audit" and s == "rejected" for _, stage, s in operations))
    return plan, data, rows


def draft(i):
    return i, "draft", "success"


def audit(i):
    return i, "audit", "success"


class EarlyCompletionMetrics(unittest.TestCase):
    def setUp(self):
        self.study = SimpleNamespace(pointer="local-only.json", title="本地测试")
        self.pointer = status.shift.LAB / self.study.pointer
        self.root = status.shift.LAB / "funding" / "fixture" / "trial"
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("network")))
        self.enterContext(patch.object(cadence, "_finished", {}))
        self.enterContext(patch.object(status.grant, "POINTER", self.study.pointer))
        self.enterContext(patch.object(status, "_read", return_value="fixture"))
        self.enterContext(patch.object(status.analysis_status, "_object", return_value={}))

    def project(self, plan, report, rows):
        with patch.object(status.grant, "plan", return_value=plan), \
                patch.object(status, "_report", return_value=report), \
                patch.object(status, "_ledger", return_value=(rows, None, None, None)):
            return throughput._project(self.pointer, "fixture", 300, self.root, plan, {}, True)

    def cycle(self, plan, report):
        with patch.object(status, "_approval", return_value=(self.root, plan, {"time": 100})), \
                patch.object(status, "_report", return_value=report), patch.object(cadence, "_finished", {}):
            return cadence._study(self.study, 300)[3]

    def assess(self, report):
        return capacity.assess(300, report, {"plans": 0}, None)

    def test_four_and_eight_questions_one_review_with_or_without_an_early_exit(self):
        for limit, asked in ((4, 4), (8, 8), (4, 1), (8, 3)):
            with self.subTest(limit=limit, asked=asked):
                operations = [draft(i) for i in range(1, asked + 1)] + [audit(asked)]
                plan, report, rows = batch("A" * limit, operations, intermediate=range(1, asked),
                                           early=[asked] if asked < limit else [], skipped=range(asked + 1, limit + 1))
                before = deepcopy((plan, report, rows))
                (pairs, failures, spans, ready, window), closed = self.project(plan, report, rows)
                self.assertTrue(closed)
                self.assertEqual((pairs, failures, ready, window["occupied"]), ([report["at"]], [], 0, 0))
                self.assertEqual(len(window["operations"]), asked + 1)
                self.assertEqual(throughput._coverage(spans, 0, 300), (asked + 1, asked + 1))
                self.assertEqual(capacity.terminal_count(report), limit)
                self.assertEqual(self.assess(report)["reason"], "independent_review")
                projected = {k: v for k, v in report.items() if not k.endswith("_indices") and k != "calls"}
                self.assertEqual(self.assess(projected), self.assess(report))
                row = self.cycle(plan, report)
                self.assertEqual((row["drafts"], row["reviews"], row["intermediate"]), (asked, 1, asked - 1))
                self.assertEqual(row["early_finished"], int(asked < limit))
                self.assertEqual(row.get("skipped", 0), limit - asked)
                self.assertEqual(row["elapsed_s"], 2 * asked + 1)
                self.assertEqual(row["timing"]["draft_only_s"], asked)
                self.assertEqual(row["timing"]["audit_only_s"], 1)
                self.assertFalse(any(k.endswith("_indices") for k in row))
                self.assertNotIn("private", str(row))
                self.assertEqual((plan, report, rows), before)

    def test_mixed_rejection_and_early_exit_release_seats_but_keep_real_reservations(self):
        # Interleaved lanes A and B finish for different reasons. C and D are still eligible.
        plan, report, rows = batch("ABABABCD", [draft(1), draft(2), (2, "audit", "rejected"),
                                                draft(3), audit(3)], intermediate=[1], early=[3],
                                   skipped=[4, 5, 6], state="ready")
        for cap, expected in ((31, 0), (32, 1), (42, 2)):
            # Four paid calls at 3 each, one refused reservation of 10.
            plan["cap"] = cap
            (pairs, failures, spans, ready, window), closed = self.project(plan, report, rows)
            self.assertFalse(closed)
            self.assertEqual((len(pairs), failures, len(spans), ready, window["occupied"]),
                             (1, [], 5, expected, 0))
        advice = self.assess(report)
        self.assertEqual(advice["reason"], "api_headroom")
        for note in ("1 条假设在复审后提前结束", "1 题被拒", "合计 3 个后续步骤未发送", "保留原费用预留"):
            self.assertIn(note, advice["evidence"])
        self.assertIsNone(self.cycle(plan, report)["elapsed_s"])

    def test_intermediate_needs_no_audit_but_a_final_draft_holds_one_seat(self):
        plan, report, rows = batch("AAAAB", [draft(1)], intermediate=[1], state="ready")
        self.assertEqual(self.assess(report)["reason"], "api_headroom")
        (pairs, _, _, ready, window), closed = self.project(plan, report, rows)
        self.assertEqual((closed, pairs, ready, window["occupied"]), (False, [], 2, 0))
        plan, report, rows = batch("AAAAB", [draft(1), draft(2)], intermediate=[1], state="ready")
        self.assertEqual(self.assess(report)["reason"], "audit_pending")
        (_, _, _, ready, window), _ = self.project(plan, report, rows)
        self.assertEqual((ready, window["occupied"]), (1, 1))

    def test_closed_mixed_lane_outcomes_only_count_confirmed_audits(self):
        plan, report, rows = batch("AABBCCDD", [draft(1), audit(1), (3, "draft", "rejected"),
                                                 draft(5), draft(7), draft(8), audit(8)],
                                   intermediate=[7], early=[1], skipped=[2, 4, 6], cut=[5],
                                   blocked=[5], state="stopped")
        (pairs, failures, spans, ready, window), closed = self.project(plan, report, rows)
        self.assertTrue(closed)
        self.assertEqual((pairs, failures, len(spans), ready, window["occupied"]), ([104, 114], [], 7, 0, 0))
        self.assertEqual(capacity.terminal_count(report), 8)
        note = self.assess(report)["evidence"]
        self.assertIn("1 条假设未完成复审而中止", note)
        self.assertIn("合计 3 个后续步骤未发送", note)
        row = self.cycle(plan, report)
        self.assertEqual((row["rejected"], row["early_finished"], row["cut_short"]), (1, 1, 1))
        self.assertEqual((row["elapsed_s"], row["timing"]["audit_only_s"]), (13, 2))

    def test_incomplete_or_foreign_exit_cannot_be_credited_as_a_review(self):
        plan, report, rows = batch("AABB", [draft(1), draft(3), audit(3)],
                                   cut=[1], blocked=[1], skipped=[2, 4], early=[3])
        self.assertFalse(capacity.valid_question_counts(report))  # Inadmissible cannot be done.
        report["state"] = "stopped"
        self.assertTrue(capacity.valid_question_counts(report))
        for change in (dict(cut_short_indices=[3]), dict(inadmissible_indices=[3]),
                       dict(cut_short=2), dict(cut_short_indices=[4]), dict(skipped_indices=[1, 4])):
            with self.subTest(change=change):
                self.assertEqual(self.assess(dict(report, **change))["reason"], "api_unknown")
        swapped = dict(report, cut_short_indices=[3], inadmissible_indices=[3], concluded_indices=[1])
        with self.assertRaises(ValueError):
            self.project(plan, swapped, rows)

    def test_inadmissible_and_paid_failure_end_a_lane_without_credit_or_double_counting(self):
        for blocked in (False, True):
            with self.subTest(blocked=blocked):
                operations = [draft(1), draft(2)] + ([] if blocked else [(2, "audit", "failed")])
                plan, report, rows = batch("AAAA", operations, intermediate=[1], cut=[2],
                                           blocked=[2] if blocked else [], skipped=[3, 4], state="stopped")
                with patch.object(throughput, "_awaiting_audit", side_effect=AssertionError("legacy fallback")):
                    (pairs, failures, spans, ready, _), closed = self.project(plan, report, rows)
                self.assertTrue(closed)
                self.assertEqual((pairs, len(failures), len(spans), ready), ([], int(not blocked), len(rows), 0))
                self.assertEqual(capacity.terminal_count(report), 4)
                self.assertEqual(self.assess(report)["reason"], "api_stopped")
                row = self.cycle(plan, report)
                self.assertEqual((row["cut_short"], row["early_finished"], row["reviews"]), (1, 0, 0))
                self.assertIsNone(row["timing"]["tail_s"])

    def test_failed_draft_allows_next_step_and_cannot_justify_skipping_it(self):
        plan, report, rows = batch("AAAA", [(1, "draft", "failed")], state="ready")
        (pairs, failures, _, ready, window), closed = self.project(plan, report, rows)
        self.assertEqual((pairs, failures, ready, window["occupied"], closed), ([], [102], 1, 0, False))
        malformed = dict(report, state="stopped", cut_short=1, cut_short_indices=[1],
                         skipped=3, skipped_indices=[2, 3, 4])
        self.assertEqual(self.assess(malformed)["reason"], "api_unknown")
        with self.assertRaises(ValueError):
            self.project(plan, malformed, rows)

    def test_malformed_counts_and_duplicate_or_conflicting_indices_are_unknown(self):
        _, report, _ = batch("AAAA", [draft(1), draft(2), audit(2)], intermediate=[1], early=[2], skipped=[3, 4])
        for change in (dict(intermediate=True), dict(early_finished=True), dict(cut_short=1),
                       dict(independent=False), dict(early_finished=2), dict(early_finished=0, concluded_indices=[]),
                       dict(intermediate_indices=[2]), dict(intermediate_indices=[0]), dict(skipped_indices=[3, 3]),
                       dict(concluded_indices=[True]), dict(concluded_indices=[5]), dict(drafts=1),
                       dict(rejected_audits=1), dict(skipped_indices="private"), dict(concluded_indices=[])):
            with self.subTest(change=change):
                result = self.assess(dict(report, **change))
                self.assertEqual(result["reason"], "api_unknown")
                self.assertNotIn("private", str(result))

    def test_signed_lanes_and_actual_calls_must_match_all_reported_skips(self):
        plan, report, rows = batch("AABB", [draft(1), audit(1)], early=[1], skipped=[2], state="ready")
        for change in (dict(skipped_indices=[3]), dict(concluded_indices=[3])):
            with self.assertRaises(ValueError):
                self.project(plan, dict(report, **change), rows)
        for field in ("concluded_indices", "skipped_indices"):
            with self.assertRaises(ValueError):
                self.project(plan, {k: v for k, v in report.items() if k != field}, rows)
        # Index 1 is final in this order, so it cannot explain a skipped successor.
        with self.assertRaises(ValueError):
            self.project(dict(plan, lanes=list("ABBB")), report, rows)
        plan, report, rows = batch("AABB", [draft(1), audit(1), draft(2)], early=[1], skipped=[2], state="ready")
        with self.assertRaises(ValueError):
            self.project(plan, report, rows)

    def test_history_with_no_indices_uses_original_draft_check_and_rejection_rules(self):
        plan, report, rows = batch("AABB", [draft(1), (3, "draft", "rejected")],
                                   blocked=[1], skipped=[4], state="ready")
        for field in ("review_mode", "intermediate", "early_finished", "cut_short", "concluded_indices",
                      "intermediate_indices", "cut_short_indices", "inadmissible_indices"):
            report.pop(field)
        with patch.object(throughput, "_awaiting_audit", return_value=False) as legacy:
            (pairs, failures, spans, ready, _), closed = self.project(plan, report, rows)
        legacy.assert_called_once()
        self.assertEqual((pairs, failures, len(spans), ready, closed), ([], [], 2, 1, False))
        self.assertEqual(self.assess(report)["reason"], "api_headroom")
