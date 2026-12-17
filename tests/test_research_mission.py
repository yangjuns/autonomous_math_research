from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import funding
from lab import mission,shift
from lab.store import digest, encode
from tools import institute_patrol


class ResearchMission(TestCase):
    def setUp(self):
        self.record=dict(proof_plans={},reviews=[dict(at="cut",verified={})])
        self.scope=dict(goal="P vs NP",question="Question",connection="Relevance",stop="Falsifier",
                        reviewed_at="cut")

    def test_no_score_for_activities_or_unrelated_answers(self):
        self.record.update(papers=99,active=30)
        focus=mission.focus(10,self.record)
        self.assertEqual([focus[k] for k in ("plans","verified","step_count","remaining")],[0]*4)
        self.assertEqual(institute_patrol.issue(dict(focus=focus,analysis=dict(active=30))),"proof_gap")

    def test_open_and_credited_steps(self):
        self.record["proof_plans"]["A"]=dict(start=1,conclusion=99)
        step=dict(self.scope,plan="A",step="start")
        self.assertTrue(mission.related(dict(proof_scope=step),self.record))
        self.record["reviews"][0]["verified"]["A"]=dict(start="independent receipt")
        f=mission.focus(10,self.record)
        self.assertEqual((f["plans"],f["verified"],f["remaining"]),(1,1,1))
        self.assertFalse(mission.related(dict(proof_scope=step),self.record))
        self.record["reviews"][0]["verified"]["A"]=dict(conclusion="premature")
        with self.assertRaises(ValueError):
            mission.focus(10,self.record)

    def test_incomplete_stale_and_unrelated(self):
        self.assertTrue(mission.related(dict(proof_scope=self.scope),self.record))
        for bad in ({},{"goal":"P vs NP"},dict(self.scope,reviewed_at="old"),
                    dict(self.scope,connection=" "),dict(self.scope,goal="interpolation")):
            self.assertFalse(mission.related(dict(proof_scope=bad),self.record))
        for plan in (dict(title="实分析"),dict(queue_node=True),dict(analysis_mathlib=True)):
            self.assertFalse(mission.related(dict(plan,proof_scope=self.scope),self.record))

    def test_director_binding_applies_only_to_exact_invoice(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        proof=root/"dashboard/proof.json"
        orders=root/"docs/director.json"
        proof.parent.mkdir()
        orders.parent.mkdir()
        funding.save(proof,self.record)
        self.enterContext(patch.object(mission,"PROOF",proof))
        plan=dict(title="fixture")
        folder=root/".lab/funding"/digest(encode(plan))
        folder.mkdir(parents=True)
        funding.save(folder/"plan.json",plan)
        self.assertFalse(mission.admissible(folder))
        funding.save(orders,[dict(direction="p-vs-np",invoice="funding/"+folder.name,proof_scope=self.scope)])
        self.assertTrue(mission.admissible(folder))
        funding.save(folder/"plan.json",dict(plan,changed=True))
        self.assertFalse(mission.admissible(folder))

    def test_live_dispatch_gate_checks_claim_and_api(self):
        # No directories or real payment requests are created.
        f=shift.LAB/"funding"/("a"*64)
        with patch.object(mission,"admissible",return_value=False):
            with self.assertRaises(shift.Limit):
                shift.claim(f,1)
            with self.assertRaises(shift.Limit):
                shift.check_api(f/"trial",1)
