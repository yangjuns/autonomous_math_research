"""Exercise the private receipt reader and public counters without a live ledger."""
from pathlib import Path
import unittest
from unittest.mock import patch

from lab import shift
from lab.store import digest, encode
from tools import separation_status as status, study_queue_status as queue, study_receipts as receipts


class ChainReceipts(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(shift, "LAB", Path("/unused")))
        self.root = shift.LAB / "frozen/trial"
        self.enterContext(patch.object(status, "_answer", side_effect=lambda root, entry: entry))
        self.enterContext(patch.object(status.grant.protocol, "body",
                                       side_effect=AssertionError("wrong review envelope")))

    def prepare(self, states, **fields):
        self.questions = [f"private question {i}" for i in range(len(states))]
        self.report = dict(independent=True, total=len(states), state="done", workers=2, active=0,
                           stages=dict(draft=0, audit=0), held=0, failed=0, inadmissible=0,
                           inadmissible_indices=[], calls=[])
        self.report.update(fields)
        self.ledger = {}
        for question, stages in zip(self.questions, states, strict=True):
            for (stage, title), state in zip(status.STAGES.items(), stages):
                op = digest(encode([status.grant.GRANT, question, stage]))
                tag = digest(encode(["frozen/trial", op]))[:10]
                self.ledger[op] = dict(claim=stage, proof="private answer", limit="test")
                self.report["calls"].append(dict(id=tag, stage=title, state=state))
        return receipts._receipts(self.root, self.questions, self.ledger, self.report)

    def test_interleaved_early_and_normal_finishes_preserve_signed_rows(self):
        rows = self.prepare([("success",), ("success",), ("success", "success"),
                             ("success", "success"), ()],
                            drafts=4, reviews=2, intermediate=2, intermediate_indices=[1, 2],
                            early_finished=1, concluded_indices=[3], skipped=1, skipped_indices=[5])
        self.assertEqual(rows[0], dict(index=1, question=self.questions[0], draft_state="success",
                                       draft=dict(claim="draft", proof="private answer", limit="test"),
                                       audit=None, audit_state="deferred"))
        self.assertEqual(rows[2]["audit"]["claim"], "audit")
        self.assertIsNone(rows[4]["draft"])
        buckets = queue._classify(self.questions, rows, self.report)
        self.assertEqual(buckets, ["intermediate", "intermediate", "concluded", "done", "skipped"])
        public = queue._counts(("x", "y", "x", "y", "x"), buckets, 2, "done", 100)
        self.assertEqual((public["state"], public["total"], public["active"]), ("done", 5, 0))
        self.assertEqual((public["done"], public["concluded"], public["intermediate"],
                          public["skipped"], public["rejected"]), (1, 1, 2, 1, 0))
        self.assertNotIn("private", str(public))
        self.assertEqual(public["lanes"][0]["concluded"], 1)
        self.assertEqual(public["lanes"][1]["done"], 1)

    def test_mid_chain_with_only_one_audit_inflight(self):
        rows = self.prepare([("success",), ("success", "inflight"), ()], drafts=2, reviews=0,
                            intermediate=1, intermediate_indices=[1], active=1, state="active",
                            stages=dict(draft=0, audit=1))
        buckets = queue._classify(self.questions, rows, self.report)
        self.assertEqual(buckets, ["intermediate", "audit_active", "ready"])
        public = queue._counts(["a"] * 3, buckets, 2, "active", 100)
        self.assertEqual((public["active"], public["audit_ready"], public["done"]), (1, 0, 0))

    def test_deferred_or_skipped_cannot_hide_a_real_operation(self):
        for metadata in (dict(intermediate=1, intermediate_indices=[1]),
                         dict(skipped=1, skipped_indices=[1])):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                self.prepare([("success", "success"), ()], drafts=1, reviews=1, **metadata)
        with self.assertRaises(ValueError):
            self.prepare([("failed",), ()], drafts=0, reviews=0, failed=1,
                         cut_short_indices=[1], skipped_indices=[2], skipped=1)

    def test_new_pending_review_does_not_use_the_old_question_envelope(self):
        rows = self.prepare([("success",), ("success",)], drafts=2, reviews=0, state="ready",
                            intermediate=1, intermediate_indices=[1])
        self.assertEqual(queue._classify(self.questions, rows, self.report),
                         ["intermediate", "audit_ready"])

    def test_shortened_failed_or_oversized_audit_is_separate_from_refusal(self):
        rows = self.prepare([("success", "failed"), (), ("success",), (), ("rejected",), (),
                             ("success",), ("success", "rejected")],
                            drafts=4, reviews=0, failed=1, inadmissible=2, inadmissible_indices=[3, 7],
                            cut_short=2, cut_short_indices=[1, 3], rejected=2,
                            skipped=3, skipped_indices=[2, 4, 6], state="stopped")
        buckets = queue._classify(self.questions, rows, self.report)
        self.assertEqual(buckets, ["cut_short", "skipped", "cut_short", "skipped",
                                   "rejected", "skipped", "failed", "rejected"])
        self.assertEqual((rows[0]["audit_state"], rows[2]["audit_state"]), ("failed", "inadmissible"))
        self.assertTrue(all(r["audit"] is None for r in rows))
        public = queue._counts("aabbccde", buckets, 2, "stopped", 100)
        self.assertEqual((public["state"], public["total"], public["failed"],
                          public["cut_short"], public["rejected"]), ("done", 8, 1, 2, 2))
        with self.assertRaises(ValueError):
            queue._classify(self.questions, rows, dict(self.report, cut_short_indices=[5]))

    def test_indices_counts_and_actual_receipts_must_agree(self):
        rows = self.prepare([("success",), ("success", "success"), ()],
                            drafts=2, reviews=1, intermediate=1, intermediate_indices=[1],
                            early_finished=1, concluded_indices=[2], skipped=1, skipped_indices=[3])
        for change in (dict(intermediate_indices=[0]), dict(intermediate_indices=[True]),
                       dict(intermediate_indices=[1, 1], intermediate=2),
                       dict(intermediate_indices=[2]), dict(intermediate=True),
                       dict(intermediate=0), dict(early_finished=0), dict(concluded_indices=[4]),
                       dict(concluded_indices=[1]), dict(concluded_indices=[3]),
                       dict(cut_short_indices=[2]), dict(cut_short=1), dict(skipped_indices=[1]),
                       dict(inadmissible=1, inadmissible_indices=[2]), dict(reviews=0)):
            report = dict(self.report, **change)
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    queue._classify(self.questions, rows, report)
                with self.assertRaises(ValueError):
                    receipts._receipts(self.root, self.questions, self.ledger, report)

    def test_skips_are_lane_local_and_must_cover_the_entire_remaining_suffix(self):
        for group in (["skipped"], ["done", "skipped"], ["failed", "skipped"], ["intermediate"],
                      ["concluded"], ["cut_short"], ["concluded", "ready"], ["cut_short", "done"],
                      ["rejected", "skipped", "ready"], ["audit_active", "concluded", "skipped"]):
            with self.subTest(group=group), self.assertRaises(ValueError):
                queue._group(["a"] * len(group), group)
        with self.assertRaises(ValueError):
            queue._group(["a", "b"], ["concluded", "skipped"])

    def test_old_independent_receipts_still_review_each_question(self):
        rows = self.prepare([("success", "success"), ("failed",), ("success", "success")],
                            drafts=2, reviews=2, failed=1)
        del self.report["inadmissible_indices"]
        buckets = queue._classify(self.questions, rows, self.report)
        self.assertEqual(queue._group(["a"] * 3, buckets), {"a": ["done", "failed", "done"]})
