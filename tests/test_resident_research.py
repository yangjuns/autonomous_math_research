"""Exercise live post binding and the handoff protocol with no cloud calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import director_model
import resident_staff
from tools.resident_research import CASES
from tools.resident_evidence import handover, verify
import json


class ResidentResearchTests(TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(tmp)
        self.row = dict(id="resident/marks/newton", start=99., end=None, state="running",
                        subject="删除步间标记 · 反例检验", department="效率部")
        self.office = dict(key="lease", state="online", expires=5000,
                           sessions=[self.row], at=100)
        self.enterContext(patch.object(director_model, "status", return_value=self.office))

    def test_independent_posts_and_teams(self):
        people = resident_staff.index()
        self.assertEqual(len(resident_staff.GROUPS), 7)
        self.assertEqual(len({name for group in resident_staff.GROUPS.values() for name in group}), 27)
        self.assertEqual(len({name for row in CASES for name in row[2:]}), 3*len(CASES))
        for topic, label, owner, analyst, reviewer in CASES:
            self.assertEqual([people[k]["department"] for k in (owner, analyst, reviewer)],
                             ["效率部", "理论研究部", "验证审计部"])
        for literal in ("爱因斯坦", "牛顿", "梁文锋", "Alan Turing", "Elon Musk"):
            self.assertTrue(any(literal in m["name"] or literal in m["aliases"] for m in people.values()))

    def test_single_slot_and_handoff(self):
        def current():
            agents = list(director_model.agents(self.root, 110))
            info = resident_staff.report(agents, self.office)
            return {m["id"]:m for m in info["members"]}
        first = current()
        self.assertEqual(len(first["newton"]["active"]), 1)
        self.assertFalse(first["einstein"]["active"])
        self.assertIn("独立推导", first["einstein"]["pending"][0])
        self.row.update(state="done", end=105, report="TOOL private\n仅供内部复核")
        self.office["sessions"].append(dict(self.row, state="running", end=None, start=106.,
            department="理论研究部", id="resident/marks/einstein", subject="独立推导"))
        second = current()
        self.assertEqual(second["newton"]["active"], [])
        self.assertEqual(len(second["einstein"]["active"]), 1)
        self.assertFalse(second["einstein"]["pending"])
        self.assertNotIn("private", str(second))
        self.assertEqual(handover(self.row), "工具样例没有通过复算，勿采用模型结论。")

    def test_no_name_reuse_or_stale_turns(self):
        self.assertIsNone(resident_staff.research_post(dict(self.row, department="理论研究部")))
        self.assertIsNone(resident_staff.research_post(dict(self.row, id="resident/marks/knuth")))
        self.assertIsNone(resident_staff.research_post(dict(self.row, id="topic/newton")))
        self.assertFalse(list(director_model.agents(self.root, 1400)))
        self.office["state"] = "expired"
        self.assertFalse(list(director_model.agents(self.root, 110)))

    def test_two_distinct_satisfying_inputs_must_reconstruct_the_same_short_record(self):
        row = dict(n=2, length=1, formula=[[-1, -2]],
                   inputs=[[[0, 0], [0, 1]], [[0, 1], [0, 1]]],
                   record=[2, 2, [1, 1], [], [[0, 1]]])
        self.assertTrue(verify("values", row))
        note = handover(dict(id="resident/values/knuth",
                             report="TOOL "+json.dumps([row])+"\n未发现碰撞"))
        self.assertIn("确认缩写碰撞", note)
        self.assertNotIn("未发现碰撞", note)
        self.assertFalse(verify("marks", row))
        self.assertFalse(verify("values", dict(row, formula=[[1, 2]])))
        self.assertFalse(verify("values", dict(row, record=[])))
        self.assertFalse(verify("values", dict(row, inputs=[row["inputs"][0]]*2)))

    def test_saved_examples_replay_without_the_cloud_or_language_model(self):
        path = Path(__file__).resolve().parents[1] / "docs/RESIDENT_WITNESSES.json"
        examples = json.loads(path.read_bytes())
        self.assertTrue(examples)
        for mode, example in examples.items():
            with self.subTest(mode=mode):
                self.assertTrue(verify(mode, example))
