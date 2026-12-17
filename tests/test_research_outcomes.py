"""Exercise the real audit/receipt binding with synthetic local inputs."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab.store import digest, encode
from tests.test_chain_decisions import chain
from tools import research_outcomes as outcomes, separation_agenda


DESIGN = "整链复审。任务是自主选题。题名｜新命题｜第一追问｜第二追问｜相对增量｜判停。"
QUESTIONS = "pursuit-x10-y4-disjunction-questions-v1"


class ResearchOutcomes(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        dashboard = root / "dashboard"
        dashboard.mkdir()
        self.docs = root / "docs"
        for folder in ("study-batches", "study-registry", "hypothesis-reviews"):
            (self.docs / folder).mkdir(parents=True)
        self.reviews = self.docs / "hypothesis-reviews"
        direction = dict(label="示例", question="所有输入？", missing="统一上界缺失",
                         next="核对指数", stop="缺统一界即停")
        (dashboard / "directions.json").write_bytes(encode({"demo": direction, "local": direction}))
        review = dict(batch="abc", audit_end=123, verdict="排除推论", reason="样例无法推广")
        (dashboard / "direction_reviews.json").write_bytes(
            encode({"demo": review, "local": dict(review, verdict="保留局部")}))

        self.name = "pursuit-x1-y2-demo"
        questions = ["private question one", "private question two"]
        entry = dict(id="case", parent="demo", title="Case Test", steps=questions, targets=[],
                     evidence="指定单个顺序", next="核对范围", stop="限于当前顺序即停")
        plan = encode(dict(name=self.name, x=1, y=2, items=[entry]))
        self.window = self.docs / "study-batches" / (self.name + ".window")
        self.window.write_bytes(plan)
        manifest = encode(dict(candidate=dict(gates=[dict(evidence=digest(plan))] * 2)))
        (self.docs / "study-registry" / ("000001-" + digest(manifest) + ".json")).write_bytes(manifest)
        study = separation_agenda.Study(self.name, "title", "context", tuple(questions), "basis", 1,
                                        lanes=("case", "case"), manifest=digest(manifest))
        (root / study.pointer).write_bytes(b"fixture")
        self.rows = [dict(index=i, question=q, draft="private draft", audit="private reply")
                     for i, q in enumerate(questions, 1)]
        self.audit = self.docs / "REVIEW.md"
        self.audit.write_text("reviewed")
        self.record = dict(window=self.name, id="case", action="refuted", review=self.audit.name,
                           at=12, audit_hash=digest(self.audit.read_bytes()), receipt_hash=digest(encode(self.rows)),
                           finding="单序失败", next="分别检查其他顺序", owner="one", reviewer="two")
        self.path = self._write(self.record)
        paper = outcomes.paper_impact
        for module, key, value in (
            (outcomes, "ROOT", root), (outcomes.cycle, "ROOT", self.docs),
            (outcomes.cycle, "DECISIONS", self.reviews), (paper, "DOCS", self.docs),
            (paper.shift, "LAB", root), (separation_agenda, "REGISTERED", (study,)),
        ):
            self.enterContext(patch.object(module, key, value))
        self.receipts = self.enterContext(patch.object(paper.study_receipts, "load_study",
                                                       return_value=({"state": "stopped"}, self.rows)))

    def _write(self, record):
        raw = encode(record)
        path = self.reviews / f"{self.name}-{digest(raw)}.json"
        path.write_bytes(raw)
        return path

    def _final(self, name=QUESTIONS, context=DESIGN, *, action="replace", failed=False):
        self.path.unlink()
        self.name = name
        self.rows = chain(4, 2)
        if failed:
            self.rows[1].update(audit=None, audit_state="failed")
        questions = tuple(row["question"] for row in self.rows)
        entry, = json.loads(self.window.read_bytes())["items"]
        plan = encode(dict(name=name, x=10, y=4, items=[dict(entry, steps=questions)],
                           context=context, review_mode="final"))
        self.window = self.docs / "study-batches" / (name + ".window")
        self.window.write_bytes(plan)
        manifest = encode(dict(candidate=dict(gates=[dict(evidence=digest(plan))] * len(questions))))
        self.registry = self.docs / "study-registry" / ("000002-" + digest(manifest) + ".json")
        self.registry.write_bytes(manifest)
        study = separation_agenda.Study(name, "title", context, questions, "basis", 1,
                                        lanes=("case",) * len(questions), manifest=digest(manifest))
        self.enterContext(patch.object(separation_agenda, "REGISTERED", (study,)))
        self.pointer = self.docs.parent / study.pointer
        self.pointer.write_bytes(encode("a" * 64))
        self.receipts.return_value = (dict(state="stopped" if failed else "done", independent=True,
                                           review_mode="final", total=len(questions)), self.rows)
        receipt = digest(encode(self.rows))
        extra = "无有效复审，改派。 " + digest(encode(self.rows[1])) if failed else ""
        self.audit.write_text(f"two {receipt} {extra}")
        self.record = dict(self.record, window=name, action=action, receipt_hash=receipt,
                           audit_hash=digest(self.audit.read_bytes()))
        self.path = self._write(self.record)

    def test_reviewed_proposal_is_neither_a_finding_nor_missing(self):
        for name, action in ((QUESTIONS, "replace"), ("pursuit-x10-y4-frege-questions-scope", "refuted")):
            with self.subTest(name=name):
                self._final(name, action=action)
                index = outcomes.search(trust="independent_review")
                self.assertEqual(index["items"], [])
                self.assertEqual(index["incomplete"], [])
                self.receipts.assert_called_with(self.pointer)

    def test_name_or_proposal_context_alone_does_not_hide_research(self):
        for name, context in ((QUESTIONS, "整链复审。核对反例。"), ("pursuit-x10-y4-disjunction-next", DESIGN)):
            with self.subTest(name=name):
                self._final(name, context, action="refuted")
                index = outcomes.search(trust="independent_review")
                self.assertFalse(index["incomplete"])
                row, = index["items"]
                self.assertEqual(row["kind"], "refutation")
                self.assertEqual(row["source"]["indices"], [2])

    def test_signed_design_still_needs_complete_receipts_and_independent_evidence(self):
        self._final()
        for file in (self.pointer, self.registry, self.window, self.audit):
            with self.subTest(file=file.name):
                original = file.read_bytes()
                file.unlink()
                self._unavailable()
                file.write_bytes(original)
        self.rows[-1]["changed"] = True
        self._unavailable()
        self.rows[-1].pop("changed")
        self.audit.write_text(self.record["receipt_hash"])
        self.path.unlink()
        self.path = self._write(dict(self.record, audit_hash=digest(self.audit.read_bytes())))
        self._unavailable()
        self._final(failed=True)
        self._unavailable()

    def test_classification_scope_and_provenance(self):
        index = outcomes.search()
        self.assertFalse(index["proof_credit"])
        self.assertFalse(index["incomplete"])
        self.assertEqual(index["counts"], dict(exploration_failure=1, missing_lemma=2, refutation=1))
        self.assertNotIn("private", str(index))
        item, = outcomes.search(["cASE", "单序"], direction="demo", kind="refutation")["items"]
        self.assertEqual(item["trust"], "independent_review")
        self.assertEqual(item["source"]["indices"], [1, 2])
        self.assertEqual(item["source"]["sha256"], digest(self.path.read_bytes()))
        self.assertEqual(item["source"]["audit_sha256"], digest(self.audit.read_bytes()))
        self.assertFalse(outcomes.search(["cASE", "不存在"])["items"])
        self.assertEqual(outcomes.search(direction="case")["items"], [item])
        self.assertEqual(outcomes.search(["限定反驳", "case"])["items"], [item])
        self.assertFalse(outcomes.search(["receipt_sha256"])["items"])

    def test_direction_review_is_not_a_counterexample(self):
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(outcomes.main(["--trust", "direction_review", "--json"]), 0)
        row, = json.loads(output.getvalue())["items"]
        self.assertEqual(row["kind"], "exploration_failure")
        self.assertEqual(row["decision"], "排除推论")
        self.receipts.assert_not_called()

    def test_stop_and_continue_are_not_refutations(self):
        self.path.unlink()
        replacement = self._write(dict(self.record, action="replace"))
        row, = outcomes.search(trust="independent_review")["items"]
        self.assertEqual(row["kind"], "exploration_failure")
        replacement.unlink()
        self._write(dict(self.record, action="continue"))
        self.assertFalse(outcomes.search(trust="independent_review")["items"])

    def _unavailable(self):
        index = outcomes.search()
        self.assertTrue(index["incomplete"])
        self.assertEqual(index["counts"]["refutation"], 0)
        self.assertEqual(index["counts"]["missing_lemma"], 2)
        self.assertNotIn("单序失败", str(index))

    def test_incomplete_changed_or_missing_evidence_fails_closed(self):
        self.rows[0]["draft"] = "changed"
        self._unavailable()
        self.rows[0]["draft"] = "private draft"
        self.rows[1]["audit"] = None
        self._unavailable()
        self.rows[1]["audit"] = "private reply"
        self.audit.write_text("changed")
        self._unavailable()
        self.audit.write_text("reviewed")
        self.window.write_bytes(self.window.read_bytes() + b" ")
        self._unavailable()

    def test_conflicting_or_self_reviews_fail_closed(self):
        conflict = self._write(dict(self.record, action="continue"))
        self._unavailable()
        conflict.unlink()
        self.path.unlink()
        self._write(dict(self.record, reviewer="one"))
        self._unavailable()

    def test_unknown_receipt_state_is_reported_by_cli(self):
        self.receipts.return_value = ({"state": "unknown"}, [])
        output = StringIO()
        with redirect_stdout(output):
            self.assertEqual(outcomes.main(["--json"]), 1)
        self.assertEqual(json.loads(output.getvalue())["incomplete"], [self.name])
