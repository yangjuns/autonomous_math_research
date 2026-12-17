"""Offline boundary checks. No real jobs or control plane calls."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import lookahead_cloud as cloud, lookahead_worker as worker


class LookaheadCloud(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(cloud.vm, "_instance", side_effect=AssertionError("offline")))
        self.job = dict(instance_id="test-vm", expires=600)
        self.key = "a"*64
        self.plan, self.script = cloud.build(self.key, self.job, 100)

    def test_heredoc_preserves_worker_and_contains_only_public_parameters(self):
        source = self.script.split("<<'PY_END'\n")[1].split("PY_END\n")[0].encode()
        self.assertEqual(source, Path(worker.__file__).read_bytes())
        self.assertEqual(self.plan["source"], cloud.digest(source))
        self.assertEqual(24, len({tuple(t["params"]) for t in self.plan["tasks"]}))
        for token in (self.key, "test-vm", "proof_scope", "__SOURCE__", "__RUN__", "__CONFIG__"):
            self.assertNotIn(token, self.script)

    def test_tiny_examples_and_cutoff(self):
        for d in (0, 1, 2):
            for m,k,expected in ((1,1,True), (2,1,False), (2,2,True)):
                row = worker.solve([2,m,1,k,d], lambda n: None, 10**11)
                self.assertIsNone(row["reason"])
                self.assertIs(row["strategy"], expected)
                self.assertIs(row["adversary"], not expected)
        self.assertEqual(worker.solve([1,1,1,1,0],lambda n: None,0)["reason"], "deadline")
        with patch.object(worker,"LIMIT",1):
            self.assertEqual(worker.solve([1,1,1,1,0],lambda n: None,10**11)["reason"], "states")

    def test_duplicate_frames_and_conflicts(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / self.key
        work = root/"lookahead"
        work.mkdir(parents=True)
        cloud.funding.save(root/"job.json", self.job)
        cloud.funding.save(work/"plan.json",self.plan)
        row = dict(id=self.plan["tasks"][0]["id"],start=120,end=150,seat=0,steps=9,split=4,
                   strategy=False,adversary=True,state="witness",reason=None)
        packet = dict(run=self.plan["run"],at=151,active=[],ended=[row],
                      drained=False,peak=1,replenished=0)
        good = worker.envelope(packet)
        bad = worker.envelope(dict(packet,at=152,ended=[dict(row,strategy=True)]))
        info = cloud.receive(root,"\n".join((good,good,bad,good[:130])),160)
        self.assertEqual((info["found"],info["checked"]),(1,0))
        self.assertIsNone(cloud.receive(root,good,161))
        changed = worker.envelope(dict(packet,at=155,ended=[dict(row,steps=11)]))
        self.assertIsNone(cloud.receive(root,changed,162))
        self.assertEqual(cloud.vm.read(work/"live.json"),packet)
