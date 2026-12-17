"""Synthetic two-minute patrols, with no provider calls or VM operations."""
from copy import deepcopy
import unittest

from tools.organization_advisor import propose


def sample(at, research=4, **changes):
    batch = dict(state="active", first_sent=890.5, at=990, total=10, drafts=2, reviews=1,
                 active=9, held=0, failed=0, inadmissible=0, peak=10, independent=True)
    batch.update(changes)
    return dict(at=at, bucket=at // 120, separation=batch, research=research, reused=True,
                api=42, inbox=23, qc=36, completed=10, last=3)


class OrganizationAdvisor(unittest.TestCase):
    def test_same_grant_delta_in_distinct_buckets_and_private_data(self):
        first = sample(1000)
        replacement = sample(1005, drafts=3, reviews=2, active=8)
        last = sample(1120, drafts=6, reviews=4, active=6)
        last["separation"].update(at=1110, note="private")
        history = [first, replacement, last]
        before = deepcopy(history)
        result = propose(history, 1130)
        self.assertEqual(set(result), {"at", "samples", "finding", "action", "check", "transition"})
        self.assertEqual(result["transition"]["state"], "parallel_prepare")
        self.assertEqual((result["at"], result["samples"]), (1130, 2))
        self.assertIn("新增初稿 3 份、复审回执 2 份", result["finding"])
        self.assertIn("API 在途 6 路", result["finding"])
        self.assertIn("云机研究 4 人", result["finding"])
        self.assertNotIn("private", str(result))
        self.assertEqual(history, before)
        self.assertEqual(result, propose(history, 1130))

    def test_new_batch_gap_invalid_and_reversed_evidence_reset_the_series(self):
        latest = sample(1240)
        for history in ([sample(1120, first_sent=900.5)], [sample(1000)],
                        [sample(1120, independent=False)], [sample(1120, total=12)],
                        [sample(1120, drafts=3)], [sample(1120, active=True)],
                        [sample(1000), dict(sample(1120), separation={"state": "unknown"})],
                        [dict(sample(1120), bucket=7)]):
            with self.subTest(history=history):
                result = propose(history + [latest], 1240)
                self.assertEqual(result["samples"], 1)
                self.assertNotIn("连续采样", result["finding"])

    def test_stale_future_and_bad_patrol_keep_both_sources_unknown(self):
        for history in ([], None, [sample(1000)], [sample(1160)], [None]):
            result = propose(history, 1151)
            self.assertEqual(result["samples"], 0)
            self.assertIn("未知", result["finding"])
            self.assertNotIn("4 人", result["finding"])

    def test_unknown_data_are_never_backfilled_from_the_previous_cut(self):
        for invalid in (None, {"state": "unknown"}, sample(1120, first_sent=None)["separation"],
                        sample(1120, peak=1)["separation"], sample(1120, reviews=-1)["separation"]):
            current = dict(sample(1120, research=None), separation=invalid)
            result = propose([sample(1000), current], 1121)
            self.assertEqual(result["samples"], 0)
            self.assertIn("API 趋势未知", result["finding"])
            self.assertIn("云机研究人数未知", result["finding"])
            self.assertNotIn("42", str(result))

    def test_pending_receipts_are_not_a_review_backlog_or_available_work(self):
        old = sample(1000, drafts=10, reviews=7, active=3)
        current = sample(1120, drafts=10, reviews=7, active=3)
        result = propose([old, current], 1121)
        self.assertIn("仍有 3 路在途", result["finding"])
        self.assertNotIn("尚未送审", result["finding"])
        self.assertNotIn("空位", result["finding"])
        self.assertNotIn("停滞", result["finding"])
        current["separation"]["at"] = 1100
        self.assertNotIn("未见新记录", propose([old, current], 1121)["finding"])

    def test_certain_review_waits_and_headroom_are_bounded(self):
        old = sample(1000, drafts=6, reviews=2, active=3)
        current = sample(1120, drafts=7, reviews=2, active=3)
        current["separation"]["at"] = 1100
        result = propose([old, current], 1121)
        self.assertIn("至少 2 份初稿尚未送审", result["finding"])
        self.assertIn("未见新增复审回执", result["finding"])
        result = propose([sample(1120, drafts=6, reviews=5, active=3)], 1121)
        self.assertIn("最多可用 2 个 API 空位", result["finding"])

    def test_inactive_dispatch_requires_a_sustained_observation(self):
        def idle(t):
            return sample(t, state="ready", drafts=3, reviews=3, active=0)
        for history in ([idle(1120), idle(1120)], [idle(1079), idle(1081)]):
            result = propose(history, 1121)
            self.assertNotIn("无新增记录", result["finding"])
        result = propose([idle(1000), idle(1120)], 1121)
        self.assertIn("无新增记录", result["finding"])
        self.assertIn("派发器", result["action"])
        self.assertIn("判停记录", result["check"])

    def test_no_dispatch_suggestions_for_closed_held_failed_or_first_gate(self):
        for fields, phrase in ((dict(state="stopped", active=0), "停止新派"),
                               (dict(active=5, held=2), "另有 2 次未结算"),
                               (dict(active=5, failed=1), "失败 1 次"),
                               (dict(active=5, inadmissible=1), "未通过复审输入检查"),
                               (dict(independent=False, active=1, drafts=0, reviews=0), "其他题未放行")):
            with self.subTest(fields=fields):
                result = propose([sample(1120, **fields)], 1121)
                self.assertIn(phrase, result["finding"])
                self.assertNotIn("空位", result["finding"])

    def test_done_requires_independent_acceptance_and_separate_vm_counts(self):
        done = sample(1120, research=0, drafts=10, reviews=10, active=0, state="done")
        done["separation"]["at"] = 1119
        result = propose([sample(1000), done], 1120)
        self.assertIn("已收齐 10/10 份", result["finding"])
        self.assertIn("云机研究 0 人。", result["finding"])
        self.assertIn("独立验收", result["check"])
        separated = [sample(1000), sample(1120, research=None), dict(done, at=1240, bucket=10)]
        self.assertIn("云机研究 0 人。", propose(separated, 1240)["finding"])
        done["research"] = 10
        self.assertNotIn("低于", propose([done], 1120)["finding"])

    def test_settled_gap_from_receipt_not_poll_or_repeated_bucket(self):
        def ended(t, **changes):
            row = sample(t, state="done", drafts=10, reviews=10, active=0)
            row["separation"].update(at=1000, **changes)
            return row
        a, b = ended(1120), ended(1240)
        self.assertEqual(propose([ended(1119)],1125)["transition"]["state"], "awaiting_next")
        self.assertEqual(propose([a,a],1121)["transition"], dict(state="check_next",seconds=120,samples=1))
        self.assertEqual(propose([a,b],1241)["transition"], dict(state="escalated",seconds=240,samples=2))
        self.assertEqual(propose([a,ended(1360)],1360)["transition"]["samples"], 1)
        closed = ended(1240, state="stopped", reviews=9, failed=1)
        self.assertEqual(propose([closed],1240)["transition"]["state"], "check_next")
        for changes in (dict(active=1),dict(held=1)):
            row = ended(1240, state="stopped", reviews=9, **changes)
            self.assertIsNone(propose([row],1240).get("transition",{}).get("seconds"))
        new = sample(1360, first_sent=1310, drafts=0, reviews=0)
        new["separation"]["at"] = 1350
        self.assertNotIn("transition",propose([a,b,new],1360))
        new["separation"].update(first_sent=None, state="ready", active=0, peak=0)
        self.assertEqual(propose([a,b,new],1360)["transition"],dict(state="awaiting_send",seconds=10,samples=0))
        left, right = ended(1199), ended(1200)
        self.assertEqual(propose([left,right],1200)["transition"]["samples"],1)

    def test_no_send_and_partial_stop_get_their_own_escalation(self):
        for fields, expected in ((dict(state="ready",first_sent=None,drafts=0,reviews=0,peak=0),"awaiting_send"),
                                 (dict(state="stopped",failed=1,drafts=0,reviews=0),"partial_stop")):
            history = [sample(t, active=0, **fields) for t in (1120,1240)]
            out=propose(history,1240)
            self.assertIn("已升级", out["finding"])
            self.assertEqual(out["transition"]["state"], expected)
            self.assertNotIn("末次回执后",out["finding"])

    def test_active_age_and_progress_do_not_use_heartbeat_as_a_receipt(self):
        row = sample(1240, oldest_inflight=901, last_receipt=1020)
        row["separation"]["at"]=1239
        state=propose([row],1240)["transition"]
        self.assertEqual((state["state"],state["seconds"],state["since_receipt"]),("inflight_watch",339,220))
        row["separation"]["last_receipt"]=1200
        self.assertEqual(propose([row],1240)["transition"]["state"],"parallel_prepare")

    def test_an_isolated_failure_cannot_block_other_receipts(self):
        result = propose([sample(1120, active=5, failed=1)], 1121)
        self.assertEqual(result["transition"]["state"],"parallel_prepare")
        self.assertIn("不重发", result["action"])
        self.assertIn("离线预检", result["action"])
