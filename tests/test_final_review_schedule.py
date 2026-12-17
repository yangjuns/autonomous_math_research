"""Exercise the real seat pool and protocol without a provider, grant or live ledger."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from lab import shift
from lab.providers import parse
from lab.store import encode
from tools import hypothesis_pool as pool, pursuit, separation as grant, separation_protocol as protocol


PENDING = dict(claim="未决：仍需下一步", proof="本步论证", limit="限于当前条件")


def study(*depths, final=True):
    lanes = tuple(f"lane-{i}" for i, depth in enumerate(depths) for _ in range(depth))
    questions = tuple(f"question {i}" for i in range(len(lanes)))
    return grant.agenda.Study(name="pursuit-x1-y4-example", title="example",
                              context="整链复审。JSON" if final else "JSON",
                              questions=questions, lanes=lanes, basis="example",
                              cap=750_000_000 * (len(lanes) + len(depths) if final else 2 * len(lanes)))


class FinalReviewSchedule(unittest.TestCase):
    def setUp(self):
        for target in ("socket.create_connection", "tools.astra_access.read_key",
                       "tools.analysis_stream_transport._request", "tools.separation.activate"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def dispatch(self, item, *, first=PENDING, audit="done", failure_limit=None, bad_drafts=()):
        calls = []
        key = "offline"

        def submit(i, stage):
            self.assertTrue(pool.owns(key, item.lanes[i]))
            calls.append((i, stage))
            if stage == "draft" and i in bad_drafts:
                return dict(state="failed", usd=0.2)
            return dict(state=audit if stage == "audit" else "done", usd=0,
                        text=encode(first if i == 0 else PENDING).decode())

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            plan = dict(start=0, expires=time.time() + grant.RATE.timeout + 60)
            if failure_limit is not None:
                plan["draft_failure_limit"] = failure_limit
            deadline = time.monotonic() + 3
            with (patch.object(shift, "LAB", root), patch.object(pool, "POOL", root / "pool"),
                  patch.multiple(grant.agenda, CURRENT=item, STUDIES=(item,)),
                  patch.object(pool.status, "_approval", return_value=(root, plan, None)),
                  patch.object(pool.status, "_read", return_value=key),
                  patch.object(pool.status, "_funded", return_value=True),
                  patch.object(grant.study, "_stopped", side_effect=lambda: time.monotonic() > deadline),
                  patch.object(grant, "plan", return_value=plan),
                  patch.object(grant, "call", side_effect=submit), redirect_stdout(StringIO())):
                self.assertEqual(pool.run(key), 0)
                self.assertIsNone(pool._owner(pool.POOL / "seat-0"))
        return calls

    def test_signed_draft_limit_frees_the_seat_without_an_audit(self):
        calls = self.dispatch(study(8, 4), failure_limit=2, bad_drafts={0, 1, 8, 10})
        self.assertEqual(calls, [(i, "draft") for i in (0, 1, 8, 9, 10, 11)] + [(11, "audit")])

    def test_unsigned_limit_does_not_shorten_a_historical_lane(self):
        calls = self.dispatch(study(4), bad_drafts={0, 1})
        self.assertEqual(calls, [(i, "draft") for i in range(4)] + [(3, "audit")])

    def test_previous_blocks_a_skipped_suffix_after_failed_drafts(self):
        item = study(4)
        rows = [dict(draft_state="failed", audit_state="unsent")] * 2 + [{}, {}]
        report = dict(state="active", skipped_indices=[3, 4])
        with (patch.object(grant.agenda, "CURRENT", item), patch.object(grant, "TOPICS", item.questions),
              patch("tools.study_receipts.load_study", return_value=(report, rows))):
            self.assertIsNone(grant._previous(1))
            with self.assertRaises(PermissionError):
                grant._previous(2)

    def test_single_seat_runs_four_then_eight_with_one_review_each(self):
        calls = self.dispatch(study(4, 8))
        expected = [(i, "draft") for i in range(4)] + [(3, "audit")]
        expected += [(i, "draft") for i in range(4, 12)] + [(11, "audit")]
        self.assertEqual(calls, expected)
        self.assertEqual(pool._terminal(dict(intermediate=10, reviews=2, failed=0, inadmissible=0)), 12)

    def test_decisive_first_question_still_needs_one_review_then_releases_seat(self):
        for claim in ("原命题已证：完整论证", "原命题已否：完整反例"):
            for state in ("done", "failed", "inadmissible"):
                with self.subTest(claim=claim, audit=state):
                    calls = self.dispatch(study(8, 4), first=dict(PENDING, claim=claim), audit=state)
                    self.assertEqual(calls, [(0, "draft"), (0, "audit"),
                                             (8, "draft"), (9, "draft"), (10, "draft"),
                                             (11, "draft"), (11, "audit")])
        self.assertEqual(pool._terminal(dict(intermediate=0, reviews=1, skipped=7,
                                             failed=0, inadmissible=0)), 8)

    def test_legacy_two_step_window_keeps_each_audit_even_with_conclusive_text(self):
        old = study(2, final=False)
        self.assertFalse(pursuit.final_review(old))
        calls = self.dispatch(old, first=dict(PENDING, claim="原命题已证：完整论证"))
        self.assertEqual(calls, [(0, "draft"), (0, "audit"), (1, "draft"), (1, "audit")])
        with patch.object(protocol, "STUDIES", (old,)):
            prompt = parse(parse(protocol.body(old.questions[0], PENDING))["input"])
            self.assertNotIn("position", prompt)
            self.assertEqual(prompt["draft"], PENDING)

    def test_pursuit_status_transitions_are_stage_specific(self):
        for stage, state in (("draft", "concluded"), ("audit", "intermediate")):
            calls = []

            def submit(i, step):
                calls.append((i, step))
                return state if step == stage else "done"

            with self.subTest(stage=stage):
                self.assertEqual(pursuit.run({"lane": range(4)}, 1, submit), 1)
                self.assertEqual(calls, [(0, "draft")] + ([(0, "audit")] if stage == "audit" else []))

    def test_protocol_permits_only_final_or_explicitly_decisive_audits(self):
        item = study(4, 8)
        with patch.object(protocol, "STUDIES", (item,)):
            for start, depth in ((0, 4), (4, 8)):
                first = item.questions[start]
                for i in range(start, start + depth - 1):
                    with self.subTest(i=i), self.assertRaises(ValueError):
                        protocol.body(item.questions[i], PENDING)
                for claim in ("原命题已证：完整论证", "原命题已否：完整反例"):
                    prompt = parse(parse(protocol.body(first, dict(PENDING, claim=claim)))["input"])
                    self.assertEqual(prompt["position"], [1, depth])
                last = item.questions[start + depth - 1]
                prompt = parse(parse(protocol.body(last, PENDING, previous=pursuit.carry(PENDING)))["input"])
                self.assertEqual(prompt["goal"], first)
                self.assertEqual(prompt["position"], [depth, depth])
                self.assertNotIn("previous", prompt)
                with self.assertRaises(ValueError):
                    protocol.body(first, None, previous=pursuit.carry(PENDING))
            for draft in (dict(PENDING, claim="未决：原命题已证：局部引理"),
                          dict(PENDING, claim="原命题已否：反例", proof=""),
                          dict(PENDING, claim="原命题已证：见附件", limit="https://example.com")):
                self.assertFalse(pursuit.decisive(draft))
                with self.assertRaises(ValueError):
                    protocol.body(item.questions[0], draft)
        short = study(2)
        with patch.object(protocol, "STUDIES", (short,)), self.assertRaises(ValueError):
            protocol.body(short.questions[0], None)

    def test_previous_requires_authenticated_unfinished_draft_in_the_same_lane(self):
        item = study(4, 8)
        parent = dict(draft_state="success", audit_state="deferred", draft=PENDING)
        rows = [parent] + [{} for _ in item.questions[1:]]
        with (patch.object(grant.agenda, "CURRENT", item), patch.object(grant, "TOPICS", item.questions),
              patch("tools.study_receipts.load_study", return_value=(dict(state="active"), rows))):
            self.assertIsNone(grant._previous(4))
            self.assertEqual(grant._previous(1), dict(claim=PENDING["claim"], limit=PENDING["limit"]))
            for audit in ("success", "failed", "unsent", "inadmissible", "deferred"):
                parent.update(audit_state=audit, draft=(dict(PENDING, claim="原命题已否：反例")
                                                       if audit == "deferred" else PENDING))
                with self.subTest(audit=audit), self.assertRaises(PermissionError):
                    grant._previous(1)

    def test_direct_intermediate_audit_is_blocked_before_request_or_reservation(self):
        item = study(4)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "trial").mkdir()
            (root / "trial" / "lab.db").touch()
            (root / grant.LOCK).touch()
            with (patch.object(shift, "LAB", root), patch.object(grant.agenda, "CURRENT", item),
                  patch.multiple(grant, TOPICS=item.questions, FINAL=True, POINTER=item.pointer),
                  patch.object(grant.funding, "read", return_value="offline"),
                  patch.object(grant.funding, "load", return_value=(root, {})),
                  patch.object(pool, "owns", return_value=True), patch.object(grant, "Store"),
                  patch.object(grant, "_draft", return_value=PENDING) as draft,
                  patch.object(protocol, "body", side_effect=AssertionError("unexpected request")),
                  patch.object(grant.model_calls, "reserve", side_effect=AssertionError("reservation"))):
                self.assertEqual(grant.call(0, "audit")["state"], "blocked")
                draft.assert_called_once()
