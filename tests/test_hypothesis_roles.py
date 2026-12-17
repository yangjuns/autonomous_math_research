"""Read the four concurrent roles from signed, isolated pool snapshots."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab import shift
from lab.store import digest, encode
from tools import hypothesis_cycle, hypothesis_status as hs, separation_agenda as agenda, study_receipts


PROPOSAL = "整链复审。任务是自主选题。题名｜命题｜第一追问｜第二追问｜相对增量｜判停。"
RESEARCH = "整链复审。独立检查原命题。"
STATES = {
    "draft": ("inflight", "unsent"), "audit": ("success", "inflight"),
    "ready": ("unsent", "unsent"), "waiting": ("success", "unsent"),
    "held": ("held", "unsent"), "failed": ("failed", "unsent"),
}


class HypothesisRoles(TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.docs = self.lab / "docs"
        self.pool = self.lab / "hypothesis-pool"
        for path in (self.pool, self.docs / "study-batches", self.docs / "study-registry"):
            path.mkdir(parents=True)
        self.orders, self.receipts = [], {}
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(hs, "PLAN", self.docs / "hypotheses.json"))
        self.enterContext(patch.object(hs, "_library", return_value={}))
        self.enterContext(patch.object(hypothesis_cycle, "DECISIONS", self.docs / "reviews"))
        self.enterContext(patch.object(agenda, "REGISTERED", self.orders))
        self.loader = self.enterContext(patch.object(
            study_receipts, "load_study", side_effect=lambda path, now: self.receipts[path]))
        for target in ("tools.thinker_inbox.read", "tools.separation.call", "tools.separation.activate",
                       "tools.hypothesis_pool.run", "socket.create_connection"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def add(self, suffix, context, *stages, state="active", signed=True):
        name = "pursuit-x10-y4-" + suffix
        items, rows, lanes = [], [], []
        for i, first in enumerate(stages):
            lane = f"group-{len(self.orders)}-{i}"
            questions = [f"private {lane} {j}" for j in range(4)]
            items.append(dict(id=lane, title="题名", evidence="依据", next="核验", targets=[], steps=questions))
            for j, question in enumerate(questions):
                draft, audit = STATES[first if j == 0 else "ready"]
                answer = dict(claim="原命题已证：样例", proof="内部论证", limit="仅限本题")
                rows.append(dict(index=len(rows) + 1, question=question, draft_state=draft,
                                 audit_state=audit, draft=answer if draft == "success" else None, audit=None))
                lanes.append(lane)
        raw = encode(dict(name=name, context=context, x=10, y=4, review_mode="final", items=items))
        hs.PLAN.write_bytes(raw)
        (self.docs / "study-batches" / (name + ".window")).write_bytes(raw)
        record = encode(dict(candidate=dict(gates=[dict(evidence=digest(raw)) for _ in rows])))
        manifest = digest(record)
        (self.docs / "study-registry" / ("000001-" + manifest + ".json")).write_bytes(record)
        study = agenda.Study(name, "题名", context, tuple(r["question"] for r in rows),
                             "依据", 1, lanes=tuple(lanes), manifest=manifest)
        self.orders.append(study)
        if not signed:
            return
        pointer = self.lab / study.pointer
        pointer.write_bytes(encode(digest(raw)))
        (self.pool / digest(raw)).write_text(study.pointer)
        counts = dict(draft=stages.count("draft"), audit=stages.count("audit"))
        report = dict(state=state, independent=True, review_mode="final", total=len(rows), workers=10,
                      active=sum(counts.values()), stages=counts, held=stages.count("held"), calls=[],
                      drafts=sum(r["draft_state"] == "success" for r in rows), reviews=0,
                      failed=stages.count("failed"), inadmissible=0)
        self.receipts[pointer] = report, rows
        return report

    def test_shared_pool_counts_only_live_calls_and_reads_each_grant_once(self):
        self.add("frege-questions", PROPOSAL, "draft", "held", "waiting", state="stopped")
        self.add("disjunction-questions-round-2", PROPOSAL, "draft", "audit", "ready")
        self.add("frege-ranks", RESEARCH, "audit", "audit", "failed")
        self.add("disjunction-test", RESEARCH, "draft", "ready")
        result = hs.read()
        self.assertEqual(result["roles"], dict(thinker_draft=2, thinker_audit=1,
                                               research_draft=1, research_audit=2))
        self.assertEqual(result["live"], 6)
        self.assertEqual(result["ready"], 2)
        self.assertEqual(self.loader.call_count, len(self.orders))
        self.assertEqual(len({call.kwargs["now"] for call in self.loader.call_args_list}), 1)
        self.assertNotIn("private", str(result))

    def test_proposal_requires_both_window_and_signed_context(self):
        self.add("frege-questions-name-only", RESEARCH, "audit")
        self.add("frege-research", PROPOSAL, "draft")
        result = hs.read()
        self.assertEqual(result["roles"], dict(thinker_draft=0, thinker_audit=0,
                                               research_draft=1, research_audit=1))

    def test_signed_idle_pool_is_observed_zero_and_unsigned_has_no_observation(self):
        self.add("frege-questions-empty", PROPOSAL, "ready", signed=False)
        self.assertEqual(hs.read()["roles"], dict.fromkeys(hs.ROLES))
        self.add("frege-questions-signed", PROPOSAL, "ready", state="ready")
        self.assertEqual(hs.read()["roles"], dict.fromkeys(hs.ROLES, 0))

    def test_unsigned_next_order_never_hides_a_live_older_window(self):
        self.add("disjunction-questions", PROPOSAL, "audit")
        self.add("frege-next", RESEARCH, "ready", signed=False)
        result = hs.read()
        self.assertEqual(result["live"], 1)
        self.assertEqual(result["roles"], dict(thinker_draft=0, thinker_audit=1,
                                               research_draft=0, research_audit=0))

    def test_missing_or_contradictory_stage_evidence_has_no_partial_totals(self):
        older = self.add("frege-questions", PROPOSAL, "draft")
        self.add("frege-ranks", RESEARCH, "audit")
        for stages in (None, {}, dict(draft=0, audit=1), dict(draft=True, audit=0)):
            with self.subTest(stages=stages), patch.dict(older, stages=stages):
                result = hs.read()
                self.assertIsNone(result["live"])
                self.assertEqual(result["roles"], dict.fromkeys(hs.ROLES))
