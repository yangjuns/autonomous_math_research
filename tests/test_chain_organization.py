"""Offline patrol projections for one independent review per hypothesis."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import funding
from lab import shift
from tools import institute_review, organization_advisor, separation_status, workflow


def batch(**changes):
    report = dict(review_mode="final", independent=True, state="done", total=4, workers=10,
                  drafts=4, reviews=1, intermediate=3, early_finished=0, cut_short=0,
                  failed=0, inadmissible=0, rejected=0, skipped=0, active=0, held=0, peak=1,
                  first_sent=800, at=990)
    return dict(report, **changes)


def patrol(report, at=1000):
    return dict(at=at, research=0, separation=report)


def advice(report):
    return organization_advisor.propose([patrol(report)], 1000)


class ChainOrganization(TestCase):
    def test_unsigned_candidates_cannot_hide_a_shortage(self):
        from tools import hypothesis_cycle
        data = dict(fresh=1, sources=1, x=10, vacant=1, ready=3, review=2,
                    last_steps=0, signed_ready=0, replace_only=1)
        report = ''.join(hypothesis_cycle.actions(data))
        self.assertIn('3 条候补尚未签批', report)
        self.assertIn('远端思考岗', report)
        self.assertIn('1 条复审失败', report)
        self.assertNotIn('排除阻塞后立即补位', report)
        report = ''.join(hypothesis_cycle.actions(dict(data, signed_ready=3)))
        self.assertNotIn('远端思考岗', report)
        self.assertIn('排除阻塞后立即补位', report)

    def test_normal_and_early_final_review_close_without_per_step_reviews(self):
        for limit, asked in ((4, 4), (8, 8), (4, 1), (8, 3)):
            with self.subTest(limit=limit, asked=asked):
                report = batch(total=limit, drafts=asked, intermediate=asked - 1,
                               early_finished=int(asked < limit), skipped=limit - asked)
                result = advice(report)
                self.assertEqual(result["transition"]["state"], "awaiting_next")
                self.assertIn("已收齐 1 份", result["finding"])
                self.assertNotIn("尚未送审", result["finding"])
                if asked < limit:
                    self.assertIn("1 条假设在复审后提前结束", result["finding"])
                    self.assertIn(f"合计 {limit - asked} 个后续步骤未发送", result["finding"])
                self.assertEqual(advice(dict(report, state="stopped"))["samples"], 0)

    def test_intermediate_steps_are_neither_pending_audits_nor_free_lanes(self):
        report = batch(state="ready", drafts=3, reviews=0)
        result = advice(report)
        self.assertIn("3 个中间问", result["finding"])
        self.assertNotIn("尚未送审", result["finding"])
        self.assertNotIn("空位", result["finding"])
        self.assertIn("至少 1 份初稿尚未送审", advice(dict(report, drafts=4))["finding"])

    def test_cut_short_keeps_failed_and_inadmissible_separate(self):
        for error in ("failed", "inadmissible"):
            with self.subTest(error=error):
                raw = batch(state="stopped", drafts=2, reviews=0, intermediate=1, cut_short=1,
                            intermediate_indices=[1], cut_short_indices=[2], skipped=2, skipped_indices=[3, 4],
                            inadmissible_indices=[2] if error == "inadmissible" else [], **{error: 1})
                public = workflow._public_batch(raw)
                result = advice(public)
                self.assertEqual(result["transition"]["state"], "awaiting_next")
                self.assertIn("1 条假设未完成复审而中止", result["finding"])
                self.assertIn("失败 1 问" if error == "failed" else "输入不合格 1 问", result["finding"])
                self.assertNotIn("已收齐", result["finding"])
                self.assertEqual(institute_review._separation(dict(raw, state="done"), 1000), {"state": "unknown"})

    def test_mixed_outcomes_keep_only_counts_in_latest_patrol_and_history(self):
        raw = batch(total=12, state="stopped", drafts=5, reviews=1, intermediate=2, early_finished=1,
                    cut_short=1, inadmissible=1, rejected=1, skipped=7, intermediate_indices=[1, 5],
                    concluded_indices=[2], cut_short_indices=[6], inadmissible_indices=[6],
                    skipped_indices=[3, 4, 7, 8, 10, 11, 12],
                    calls=[dict(id="private", state="rejected", stage=separation_status.STAGES["audit"])])
        original = deepcopy(raw)
        public = workflow._public_batch(raw)
        self.assertEqual(public["rejected_audits"], 1)
        self.assertNotIn("_indices", str(public))
        self.assertNotIn("calls", public)
        snapshot = dict(patrol(raw), vm_live=True, fresh=True, paused=False, empty=True, pending=0,
                        inbox=0, timeouts=0, intake={}, integrity=dict(total=0, verified=0),
                        flow=dict(paired=0, returned=0, available=0, missing=0))
        record = institute_review.update({}, snapshot, "one")
        for row in (record["latest"], record["patrol"], record["history"][-1]):
            self.assertEqual(row["separation"], {k: v for k, v in public.items() if k != "rejected_audits"})
        self.assertNotIn("private", str(record))
        self.assertNotIn("_indices", str(record))
        text = record["proposal"]["finding"]
        for phrase in ("提前结束", "未完成复审而中止", "1 题被拒", "保留原费用预留"):
            self.assertIn(phrase, text)
        self.assertEqual(text.count("7 个后续步骤未发送"), 1)
        self.assertEqual(raw, original)

    def test_invalid_outcomes_or_private_indices_do_not_survive_projection(self):
        for changes in (dict(intermediate=True), dict(early_finished=True), dict(cut_short=-1),
                        dict(intermediate_indices=[1, 1, 2]), dict(intermediate=2), dict(cut_short=1),
                        dict(early_finished=1), dict(independent=False), dict(review_mode="private")):
            with self.subTest(changes=changes):
                raw = batch(**changes)
                self.assertEqual(workflow._public_batch(raw), {"state": "unknown"})
                self.assertEqual(institute_review._separation(raw, 1000), {"state": "unknown"})

    def test_rewound_intermediate_count_or_mode_change_resets_series(self):
        current = batch(drafts=2, reviews=0, intermediate=1, state="ready")
        older = dict(current, intermediate=0)
        older.pop("review_mode")
        for previous in (dict(current, intermediate=2), older):
            history = [patrol(previous), patrol(current, 1120)]
            self.assertEqual(organization_advisor.propose(history, 1120)["samples"], 1)

    def test_workflow_proposals_match_the_same_review_mode_and_outcomes(self):
        report = batch(state="active", active=1, reviews=0, drafts=3, intermediate_indices=[1, 2, 3])
        with TemporaryDirectory() as temp, patch.object(shift, "LAB", Path(temp)), \
                patch.object(workflow.verification_sync, "display", return_value=None), \
                patch("tools.experiment_status.summary", return_value=None), \
                patch("tools.analysis_status.summary", return_value=None), \
                patch("tools.study_cadence.summary", return_value=None), \
                patch("tools.hypothesis_status.shared_usage", return_value=None), \
                patch("tools.separation_status.summary", return_value=report):
            folder = shift.LAB / "night-watch"
            folder.mkdir()
            for change in ({}, dict(intermediate=2), dict(early_finished=1), dict(cut_short=1),
                           dict(review_mode=None)):
                with self.subTest(change=change):
                    saved = dict(workflow._public_batch(report), **change)
                    funding.save(folder / "organization.json", dict(at=1000, history=[patrol(saved)]))
                    current = workflow.snapshot(1005)
                    self.assertNotIn("_indices", str(current["separation"]))
                    self.assertEqual("proposal" in current["capacity_review"], not change)
