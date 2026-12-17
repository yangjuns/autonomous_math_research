"""Check public registration counts against verified per-question receipt shapes."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lab import shift
from lab.store import digest, encode
from tools import hypothesis_cycle as cycle, hypothesis_status as hs
from tools import separation_agenda as agenda, study_receipts


STATES = {
    "wait": ("unsent", "unsent"), "live": ("inflight", "unsent"), "lost": ("failed", "unsent"),
    "held": ("held", "unsent"), "deferred": ("success", "deferred"), "skip": ("skipped", "unsent"),
    "audit": ("success", "inflight"), "done": ("success", "success"), "early": ("success", "success"),
    "failed": ("success", "failed"), "cut": ("success", "failed"), "invalid": ("success", "inadmissible"),
}


class HypothesisStatusCounts(unittest.TestCase):
    def setUp(self):
        lab = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.docs = lab / "docs"
        self.pool = lab / "hypothesis-pool"
        for directory in (self.pool, self.docs / "study-batches", self.docs / "study-registry"):
            directory.mkdir(parents=True)
        self.enterContext(patch.object(shift, "LAB", lab))
        self.enterContext(patch.object(hs, "PLAN", self.docs / "hypotheses.json"))
        self.enterContext(patch.object(hs, "_library", return_value={}))
        self.enterContext(patch.object(cycle, "DECISIONS", self.docs / "reviews"))
        self.orders, self.receipts = [], {}
        self.enterContext(patch.object(agenda, "REGISTERED", self.orders))
        self.enterContext(patch.object(study_receipts, "load_study",
                                       side_effect=lambda pointer, now: self.receipts[pointer]))

    def add(self, name, lanes, *, final=True, state="active"):
        name = "pursuit-x10-y4-" + name
        context = "整链复审。private" if final else "private"
        items, rows, ids, states = [], [], [], []
        for lane, sequence in lanes.items():
            questions = []
            for token in sequence.split():
                q = f"private {lane} {len(rows)}"
                draft, audit = STATES[token]
                claim = "原命题已证：内部论证" if token in ("early", "cut", "invalid") else "内部论证"
                answer = dict(claim=claim, proof="未披露的推导", limit="未披露的范围")
                rows.append(dict(index=len(rows)+1, question=q, draft_state=draft, audit_state=audit,
                                 draft=answer if draft == "success" else None,
                                 audit=answer if audit == "success" else None))
                questions.append(q)
                states.append(token)
                ids.append(lane)
            items.append(dict(id=lane, title="题名", evidence="文献", next="判停", targets=[],
                              steps=questions, y=len(questions)))
        plan = dict(name=name, x=10, y=4, context=context, items=items)
        stages = dict(draft=states.count("live"), audit=states.count("audit"))
        report = dict(state=state, total=len(rows), independent=True, workers=10, stages=stages,
                      active=sum(stages.values()), held=states.count("held"), calls=[],
                      drafts=sum(bool(r["draft"]) for r in rows), reviews=sum(bool(r["audit"]) for r in rows),
                      failed=sum(t in ("failed", "cut", "lost") for t in states),
                      inadmissible=states.count("invalid"))
        if final:
            plan["review_mode"] = report["review_mode"] = "final"
            for key, tokens in (("intermediate", ("deferred",)), ("concluded", ("early",)),
                                ("cut_short", ("cut", "invalid")), ("skipped", ("skip",)),
                                ("inadmissible", ("invalid",))):
                indices = [i for i, t in enumerate(states, 1) if t in tokens]
                report[key + "_indices"] = indices
                report["early_finished" if key == "concluded" else key] = len(indices)
        raw = encode(plan)
        hs.PLAN.write_bytes(raw)
        (self.docs / "study-batches" / (name + ".window")).write_bytes(raw)
        record = encode(dict(candidate=dict(gates=[dict(evidence=digest(raw)) for _ in rows])))
        manifest = digest(record)
        (self.docs / "study-registry" / ("000001-" + manifest + ".json")).write_bytes(record)
        pointer = shift.LAB / f"separation-{name}.json"
        pointer.write_bytes(encode(digest(raw)))
        (self.pool / digest(raw)).write_text(pointer.name)
        self.orders.append(SimpleNamespace(name=name, pointer=pointer.name, context=context, manifest=manifest,
                                           questions=tuple(r["question"] for r in rows), lanes=tuple(ids)))
        self.receipts[pointer] = report, rows
        return rows

    def test_stopped_order_and_running_failed_prefix_do_not_enter_review(self):
        self.add("stopped", {**{f"failed-{i}": "lost wait wait wait" for i in range(4)},
                             "unsettled": "held wait wait wait"}, state="stopped")
        self.add("older", {"nested": "lost lost live wait wait wait wait wait",
                            "finished": "early skip skip skip"})
        self.add("latest", {"active": "live wait wait wait", "spare": "wait wait wait wait"})
        result = hs.read()
        self.assertEqual((result["live"], result["vacant"], result["ready"]), (2, 8, 1))
        self.assertEqual((result["review"], result["replace_only"], result["draft_failed"]), (1, 0, 2))
        items = {r["id"]: r for r in result["items"]}
        self.assertEqual(set(items), {"nested", "finished", "active", "spare"})
        self.assertEqual(items["nested"]["state"], "在途，前步初稿缺件")
        self.assertEqual(items["finished"]["state"], "待复核")
        self.assertEqual(sum(r["draft_failed"] for r in result["inactive"]), 4)
        self.assertEqual(sum(r["held"] for r in result["inactive"]), 1)
        self.assertNotIn("private", str(result))
        self.assertNotIn("未披露", str(result))

    def test_only_a_genuine_terminal_audit_failure_can_be_reassigned(self):
        self.add("mixed", {"first": "cut skip skip skip", "last": "deferred deferred deferred failed",
                           "success": "deferred deferred deferred done", "missing": "lost early skip skip",
                           "incomplete": "lost cut skip skip", "invalid": "invalid skip skip skip",
                           "audit": "deferred deferred deferred audit", "held": "held wait wait wait"})
        result = hs.read()
        self.assertEqual((result["review"], result["replace_only"], result["live"]), (3, 2, 1))
        self.assertEqual((result["draft_failed"], result["held"], result["inadmissible"]), (2, 1, 1))
        labels = {i["id"]: i["state"] for i in result["items"]}
        self.assertEqual({k for k, v in labels.items() if "仅可改派" in v}, {"first", "last"})
        self.assertEqual(labels["held"], "未结")
        self.assertEqual(labels["invalid"], "复审输入不合格")
        self.assertEqual(labels["audit"], "在途，独立复审中")
        with patch.object(cycle, "records", return_value={
                "first": dict(action="replace", finding="缺件", next="改派"),
                "success": dict(action="continue", finding="已核", next="继续")}):
            registered = hs.read()
        self.assertEqual((registered["review"], registered["replace_only"], registered["decisions"]), (1, 1, 2))

    def test_legacy_requires_all_pairs_or_only_the_last_audit_failed(self):
        self.add("legacy", {"complete": "done done done done", "replace": "done done done failed",
                            "lost": "done lost done done", "running": "failed done live wait"}, final=False)
        result = hs.read()
        self.assertEqual((result["review"], result["replace_only"], result["live"]), (2, 1, 1))
        self.assertEqual(result["items"][2]["state"], "初稿缺件")

    def test_no_review_for_missing_body_or_false_early_stop(self):
        rows = self.add("invalid", {"early": "early skip skip skip", "cut": "cut skip skip skip",
                                    "other": "live wait wait wait"})
        rows[0]["audit"]["proof"] = " "
        rows[4]["draft"]["claim"] = "未完成"
        result = hs.read()
        self.assertEqual((result["review"], result["replace_only"], result["live"]), (0, 0, 1))
        self.assertNotIn("待复核", str(result))

    def test_current_stopped_order_reports_gaps_without_reviews_or_reserves(self):
        self.add("held", {"draft": "lost wait wait wait", "unknown": "held wait wait wait"}, state="stopped")
        result = hs.read()
        self.assertEqual((result["review"], result["ready"], result["live"]), (0, 0, 0))
        self.assertEqual((result["draft_failed"], result["held"]), (1, 1))
        self.assertEqual([r["state"] for r in result["items"]], ["初稿缺件", "未结"])
