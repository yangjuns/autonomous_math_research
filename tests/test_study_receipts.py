"""Use throwaway separation ledgers. Never contact a provider or read a live grant."""
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

import funding
from lab import model_calls
from lab.store import encode
from tests import test_separation_status as fixtures
from tools import separation_status as status, study_receipts as receipts


class StudyReceipts(unittest.TestCase):
    def setUp(self):
        self.s = fixtures.SeparationStatus()
        self.addCleanup(self.s.doCleanups)
        self.s.setUp()

    def test_current_and_named_batches_keep_signed_order_and_separate_answers(self):
        s = self.s
        old = s.pointer
        s.finish(s.start(0, 102), 103)
        s.independent()
        draft = dict(fixtures.ANSWER, claim="测试初稿")
        audit = dict(fixtures.ANSWER, claim="退回")
        s.finish(s.start(7, 104), 105, text=encode(draft).decode())
        s.finish(s.start(7, 106, "audit", draft=draft), 107, text=encode(audit).decode())
        s.start(2, 108)
        before = s.store.db.total_changes
        report, rows = receipts.load_study(now=109)
        self.assertEqual(report, status.summary(109))
        self.assertEqual([r["index"] for r in rows], list(range(1, 11)))
        self.assertEqual([r["question"] for r in rows], s.plan["questions"])
        self.assertEqual(rows[7], dict(index=8, question=s.plan["questions"][7], draft=draft, audit=audit,
                                       draft_state="success", audit_state="success"))
        self.assertEqual((rows[2]["draft_state"], rows[2]["audit_state"]), ("inflight", "unsent"))
        self.assertIsNone(rows[2]["draft"])
        self.assertIsNone(rows[0]["audit"])
        self.assertNotIn(draft["claim"], str(report))
        for pointer in (old.name, old):
            prior, items = receipts.load_study(pointer, 109)
            self.assertEqual((prior["total"], prior["drafts"], prior["reviews"]), (12, 1, 0))
            self.assertEqual(items[0]["draft"], fixtures.ANSWER)
            self.assertEqual((items[0]["audit_state"], items[0]["audit"]), ("unsent", None))
        self.assertEqual(s.store.db.total_changes, before)

    def test_invalid_payment_missing_answer_and_unsettled_work_return_no_text(self):
        s = self.s
        s.independent()
        s.finish(s.start(0, 102), 103)
        s.finish(s.start(0, 104, "audit"), 105, usage=dict(fixtures.USAGE, cached_tokens=0))
        missing = s.start(1, 106)
        s.finish(missing, 107, text=encode(dict(fixtures.ANSWER, claim="缺件")).decode())
        ref, = s.store.sql("SELECT result FROM model_calls WHERE id=?", (missing,)).fetchone()
        (s.store.objects / ref).unlink()
        s.finish(s.start(2, 108), 109, error="invalid answer")
        s.start(3, 110, sent=False)
        op = s.start(4, 111, slot=1)
        s.tick = 112
        model_calls.settle(s.store, op, dict(error="transport"), None, True)
        report, rows = receipts.load_study(now=113)
        self.assertEqual((report["failed"], report["held"], report["reviews"]), (3, 2, 0))
        self.assertEqual(rows[0]["draft"], fixtures.ANSWER)
        self.assertEqual(rows[0]["audit_state"], "failed")
        self.assertTrue(all(r["audit"] is None for r in rows))
        self.assertTrue(all(r["draft"] is None for r in rows[1:]))
        self.assertEqual([r["draft_state"] for r in rows[1:6]], ["failed", "failed", "held", "held", "unsent"])

    def test_inadmissible_audit_preserves_only_the_valid_draft(self):
        s = self.s
        s.independent()
        draft = dict(fixtures.ANSWER, proof="字" * 2000)
        s.finish(s.start(0, 102), 103, text=encode(draft).decode())
        report, rows = receipts.load_study(now=104)
        self.assertEqual((report["drafts"], report["reviews"], report["inadmissible"]), (1, 0, 1))
        self.assertEqual((rows[0]["draft"], rows[0]["audit"], rows[0]["audit_state"]),
                         (draft, None, "inadmissible"))

    def test_mismatched_draft_never_exposes_the_pair(self):
        s = self.s
        s.finish(s.start(0, 102), 103)
        s.finish(s.start(0, 104, "audit", draft=dict(fixtures.ANSWER, proof="其他稿")), 105)
        self.assertEqual(receipts.load_study(now=106), ({"state": "unknown"}, []))

    def test_absent_or_untrusted_pointer_and_tampered_approval(self):
        s = self.s
        s.finish(s.start(0, 102), 103)
        for invalid in ("../separation.json", s.folder / "separation.json", "other.json"):
            self.assertEqual(receipts.load_study(invalid, 104), ({"state": "unknown"}, []))
        funding.save(s.folder / "decision.json", dict(s.receipt, state="declined"))
        self.assertEqual(receipts.load_study(now=104), ({"state": "unknown"}, []))
        s.pointer.unlink()
        self.assertEqual(receipts.load_study(now=104), (None, []))
        s.pointer.symlink_to(s.folder / "plan.json")
        self.assertEqual(receipts.load_study(now=104), ({"state": "unknown"}, []))

    def test_settlement_during_validation_does_not_mix_snapshots(self):
        s = self.s
        op = s.start(0, 102)
        verify = status._report

        def settle(*args):
            report = verify(*args)
            s.finish(op, 103)
            return report

        with patch.object(status, "_report", side_effect=settle):
            self.assertEqual(receipts.load_study(now=104), ({"state": "unknown"}, []))
        self.assertEqual(receipts.load_study(now=104)[1][0]["draft"], fixtures.ANSWER)

    def test_new_pointer_invalidates_the_current_cut_without_replacing_a_named_batch(self):
        s = self.s
        old = s.pointer
        s.finish(s.start(0, 102), 103)
        verify = status._report

        def change_pointer(*args):
            report = verify(*args)
            s.independent()
            return report

        with patch.object(status, "_report", side_effect=change_pointer):
            self.assertEqual(receipts.load_study(now=104), ({"state": "unknown"}, []))
        self.assertEqual(receipts.load_study(old, 104)[1][0]["draft"], fixtures.ANSWER)

    def test_a_withdrawn_approval_cannot_release_an_earlier_validated_answer(self):
        s = self.s
        s.finish(s.start(0, 102), 103)
        verify = status._report

        def withdraw(*args):
            report = verify(*args)
            funding.save(s.folder / "decision.json", dict(s.receipt, state="declined"))
            return report

        with patch.object(status, "_report", side_effect=withdraw):
            self.assertEqual(receipts.load_study(now=104), ({"state": "unknown"}, []))

    def test_cli_omits_answers_questions_ids_and_local_paths(self):
        s = self.s
        op = s.start(0, 102)
        s.finish(op, 103)
        s.finish(s.start(0, 104, "audit"), 105, text=encode(dict(fixtures.ANSWER, claim="退回")).decode())
        for argv in ([], [s.pointer.name]):
            output = StringIO()
            with redirect_stdout(output):
                self.assertEqual(receipts.main(argv), 0)
            payload = json.loads(output.getvalue())
            self.assertEqual(payload["report"]["reviews"], 1)
            self.assertNotIn("calls", payload["report"])
            self.assertEqual(payload["rows"][0], dict(index=1, draft_state="received", audit_state="received"))
            for secret in (*fixtures.ANSWER.values(), "退回", s.plan["questions"][0], s.key, op, str(s.folder)):
                self.assertNotIn(secret, str(payload))
