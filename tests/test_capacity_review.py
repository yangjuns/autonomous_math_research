"""Synthetic patrol cuts. No network access, leases or paid calls."""
import json
import unittest
from copy import deepcopy

from tools.capacity_review import assess


NOW = 200
FOCUS = dict(goal="P vs NP", plans=0)


def batch(**changes):
    return dict(dict(state="ready", total=12, drafts=0, reviews=0, active=0, held=0, failed=0), **changes)


def pool(**changes):
    queue = dict(ready=5, busy=12, reviewing=0, review_slots=3, dead=0, remaining=413)
    return dict(dict(live=True, at=180, expires=220, drained=False, seats=12, active=12,
                     queued=5, queue=queue), **changes)


class CapacityReview(unittest.TestCase):
    def test_no_current_grant_or_useful_queue(self):
        for old in (None, pool(maintenance=True), pool(stopped=True), pool(drained=True)):
            result = assess(NOW, None, FOCUS, old)
            self.assertEqual(result["reason"], "proof_gap")
            self.assertIn("暂无增租", result["action"])
            self.assertNotIn("待派 5 项", result["evidence"])
            self.assertNotIn("413", result["evidence"])
        self.assertEqual(assess(NOW, None, {"plans": 1}, None)["reason"], "proof_review")
        final = assess(NOW, None, {"plans": 1, "remaining": 0}, None)
        self.assertEqual(final["reason"], "final_review")
        self.assertIn("独立复查", final["action"])
        self.assertEqual(assess(NOW, None, None, None)["reason"], "focus_unknown")

    def test_legacy_grants_still_require_the_first_draft(self):
        for first in (batch(), batch(state="active", active=1, independent=False)):
            result = assess(NOW, first, FOCUS, None)
            self.assertEqual(result["reason"], "first_draft")
            self.assertIn("有效初稿", result["action"])
            self.assertNotIn("再并行", result["action"])

    def test_independent_drafts_can_fill_all_ten_slots_before_any_receipt(self):
        for active in (0, 1, 6, 9, 10):
            with self.subTest(active=active):
                current = batch(independent=True, total=10, state="active" if active else "ready",
                                active=active, stages=dict(draft=active, audit=0))
                result = assess(NOW, current, FOCUS, None)
                self.assertNotIn("首题", result["action"])
                if active < 10:
                    self.assertEqual(result["reason"], "api_headroom")
                    self.assertIn(f"最多再并行 {10 - active} 路", result["action"])
                else:
                    self.assertEqual(result["reason"], "api_inflight")
                    self.assertNotIn("再并行", result["action"])

    def test_independent_audit_need_not_wait_for_the_other_nine_drafts(self):
        current = batch(independent=True, total=10, state="active", drafts=1,
                        active=9, stages=dict(draft=9, audit=0))
        result = assess(NOW, current, FOCUS, None)
        self.assertEqual(result["reason"], "audit_pending")
        self.assertIn("最多再并行 1 路", result["action"])
        current.update(active=10, stages=dict(draft=9, audit=1))
        self.assertEqual(assess(NOW, current, FOCUS, None)["reason"], "api_inflight")

    def test_independent_truncation_leaves_other_audits_available(self):
        current = batch(independent=True, total=10, state="active", drafts=1,
                        failed=1, active=8, stages=dict(draft=8, audit=0))
        result = assess(NOW, current, FOCUS, None)
        self.assertEqual(result["reason"], "api_failed")
        self.assertIn("其余题目", result["action"])
        self.assertIn("不重发", result["action"])
        self.assertNotIn("首题", result["action"])

    def test_only_a_boolean_independent_flag_can_change_release_policy(self):
        for flag in ("false", "true", 0, 1, None, {}, []):
            with self.subTest(flag=flag):
                result = assess(NOW, batch(total=10, independent=flag), FOCUS, None)
                self.assertEqual(result["reason"], "api_unknown")
                self.assertNotIn("再并行", result["action"])

    def test_inadmissible_reviews_do_not_create_a_spurious_vacancy(self):
        current = batch(independent=True, state="active", total=10, drafts=9, reviews=7,
                        inadmissible=1, active=2, stages=dict(draft=1, audit=1))
        result = assess(NOW, current, FOCUS, None)
        self.assertEqual(result["reason"], "api_inflight")
        self.assertNotIn("再并行", result["action"])
        self.assertIn("1 份初稿未通过复审输入检查", result["evidence"])
        for invalid in (True, -1, 2, 3):
            with self.subTest(inadmissible=invalid):
                result = assess(NOW, dict(current, inadmissible=invalid), FOCUS, None)
                self.assertEqual(result["reason"], "api_unknown")

    def test_one_request_per_unfinished_question_and_ten_in_all(self):
        first = batch(state="active", drafts=1, active=1, stages=dict(draft=0, audit=1))
        result = assess(NOW, first, FOCUS, None)
        self.assertEqual(result["reason"], "api_headroom")
        self.assertIn("最多再并行 9 路", result["action"])
        pending = batch(state="active", drafts=10, reviews=8, active=3, stages=dict(draft=2, audit=1))
        result = assess(NOW, pending, FOCUS, None)
        self.assertEqual(result["reason"], "audit_pending")
        self.assertIn("最多再并行 1 路", result["action"])
        pending.update(active=4, stages=dict(draft=2, audit=2))
        self.assertEqual(assess(NOW, pending, FOCUS, None)["reason"], "api_inflight")

    def test_api_pressure_is_not_vm_pressure(self):
        full = batch(state="active", drafts=3, active=10, stages=dict(draft=9, audit=1))
        result = assess(NOW, full, FOCUS, pool(maintenance=True))
        self.assertEqual(result["reason"], "api_limit")
        self.assertIn("10 路", result["conclusion"])
        self.assertIn("暂无增租", result["action"])
        self.assertNotIn("满席", result["conclusion"])

    def test_reservations_are_separate_from_requests_in_flight(self):
        current = batch(state="active", drafts=4, reviews=1, active=2, held=1, failed=1)
        result = assess(NOW, current, FOCUS, None)
        self.assertEqual(result["reason"], "api_held")
        self.assertIn("在途 2/10 路，另有 1 次未结算，失败 1 次", result["evidence"])
        current.update(held=0)
        self.assertEqual(assess(NOW, current, FOCUS, None)["reason"], "api_failed")
        current.update(state="stopped")
        self.assertEqual(assess(NOW, current, FOCUS, None)["reason"], "api_stopped")

    def test_model_receipts_require_independent_review(self):
        result = assess(NOW, batch(state="done", drafts=12, reviews=12), FOCUS, None)
        self.assertEqual(result["reason"], "independent_review")
        self.assertIn("独立核对", result["action"])
        self.assertIn("完整方案 0 份", result["evidence"])

    def test_no_capacity_from_expired_or_stale_snapshots(self):
        for stale in (pool(live=False), pool(at=164), pool(at=201), pool(expires=200)):
            result = assess(NOW, None, FOCUS, stale)
            self.assertEqual(result["reason"], "vm_unknown")
            self.assertNotIn("待派 5 项", result["evidence"])
            self.assertNotIn("空闲", result["conclusion"])
        self.assertEqual(assess(NOW, None, FOCUS, pool(at=165))["reason"], "vm_pressure")

    def test_review_claims_are_not_search_occupancy(self):
        vm = pool()
        vm["queue"]["reviewing"] = 5
        result = assess(NOW, None, FOCUS, vm)
        self.assertEqual(result["reason"], "vm_review")
        self.assertIn("至少有 2 项", result["conclusion"])
        vm["queue"]["reviewing"] = 3
        result = assess(NOW, None, FOCUS, vm)
        self.assertEqual(result["reason"], "vm_pressure")
        self.assertIn("确认算力饱和后", result["action"])
        vm["queued"] = vm["queue"]["ready"] = 0
        self.assertNotEqual(assess(NOW, None, FOCUS, vm)["reason"], "vm_pressure")
        vm["active"] = vm["queue"]["busy"] = 0
        self.assertEqual(assess(NOW, None, FOCUS, vm)["reason"], "vm_acceptance")

    def test_review_priority_with_both_sources_reporting(self):
        vm = pool()
        vm["queue"]["reviewing"] = 8
        result = assess(NOW, batch(active=1, state="active"), FOCUS, vm)
        self.assertEqual(result["reason"], "vm_review")
        self.assertIn("有效初稿", result["action"])
        blocked = assess(NOW, batch(held=1), FOCUS, vm)
        self.assertEqual(blocked["reason"], "api_held")
        self.assertIn("独立复核", blocked["action"])

    def test_check_missing_progress_before_adding_searchers(self):
        vm = pool(active=9)
        self.assertEqual(assess(NOW, None, FOCUS, vm)["reason"], "vm_leases")
        vm["queue"]["busy"] = 9
        result = assess(NOW, None, FOCUS, vm)
        self.assertEqual(result["reason"], "vm_dispatch")
        self.assertIn("3 个现有搜索席", result["action"])
        vm["queue"]["dead"] = 1
        self.assertEqual(assess(NOW, None, FOCUS, vm)["reason"], "vm_leases")

    def test_only_fixed_public_strings_and_checked_counts_leave_the_projection(self):
        secret = "<private>"
        for report in ({"state": "unknown"}, batch(total=True), batch(active=11),
                       batch(held=secret), batch(reviews=2), batch(drafts=-1)):
            result = assess(NOW, report, FOCUS, None)
            self.assertEqual(result["reason"], "api_unknown")
            self.assertNotIn(secret, json.dumps(result))
        inputs = (batch(calls=[dict(id=secret)]), dict(FOCUS, blocker=secret), pool(note=secret))
        before = deepcopy(inputs)
        result = assess(NOW, *inputs)
        self.assertEqual(result["at"], NOW)
        self.assertEqual(set(result), {"at", "reason", "conclusion", "action", "evidence"})
        self.assertNotIn(secret, json.dumps(result))
        self.assertEqual(inputs, before)
        self.assertEqual(result, assess(NOW, *inputs))
