"""Exercise queue reconciliation on a temporary ledger without provider or fleet access."""
from concurrent.futures import Future
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import funding
from lab import shift
from lab.store import Store, digest, encode
from tools import analysis_bridge as bridge

QUESTION = "本条仅作合成回执，核验队列阶段的转换条件。"
OTHER = "另一个独立合成样例，用于校验不同队列编号。"


class AnalysisBridgeTest(unittest.TestCase):
    def setUp(self):
        lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", lab))
        self.folder = lab / "funding" / ("a"*64)
        self.store = Store(self.folder / "trial", clock=lambda: 100)
        self.addCleanup(self.store.db.close)
        (self.folder / "admission").mkdir()
        self.cfg = dict(run="fixture", expires=2200)
        funding.save(self.folder / "fleet.json", self.cfg)
        self.state = dict(run="fixture", revision=0, ready=[], done=[], reviewable=[], reviewed=[], stop=False)
        self.stopped = self.enterContext(patch.object(bridge.growth_study, "_stopped", return_value=False))
        self.enterContext(patch.object(bridge.analysis_status, "summary", return_value={}))
        for module, name in ((bridge.grant.astra_access, "read_key"), (bridge.growth_study, "_request"),
                             (bridge.fleet, "exchange"), (bridge.grant, "call")):
            self.enterContext(patch.object(module, name, side_effect=AssertionError("external access")))

    def row(self, i, stage, claim=QUESTION, *, pending=False, held=False, error=False, mismatch=False):
        body = bridge.grant._body(i, stage, self.folder)
        proof = dict(request_sha256=digest(body), grant=self.folder.name)
        if mismatch:
            proof["grant"] = "b"*64
        answer = dict(claim=claim, proof="合成回执", limit="仅供测试")
        receipt = dict(model=bridge.grant.RATE.model, usage={"cost_nusd": 100}, text=encode(answer).decode())
        if error or held:
            receipt = dict(error="invalid answer" if error else "http")
        op = bridge.grant.operation(i, stage)
        self.store.sql("""INSERT OR REPLACE INTO model_calls(id,inputs,bound,result,cost,breach)
                          VALUES (?,?,?,?,?,?)""",
                       (op, self.store.put(proof), bridge.grant.RATE.bound,
                        None if pending else self.store.put(receipt), None if pending or held else 100, int(held)))

    def step(self, rejected=(), now=100):
        self.state, lookup = bridge.reconcile(self.folder, self.state, now, set(rejected))
        return lookup

    def finish_proposers(self):
        for i in range(1, 30):
            self.row(i, "propose", "无")

    def test_pending_receipts_and_valid_transitions_through_final_stop(self):
        self.row(0, "propose", pending=True)
        self.step()
        self.assertEqual(self.state["revision"], 0)
        self.row(0, "propose")
        self.finish_proposers()
        self.step()
        self.assertEqual(self.state["ready"], [0])
        self.assertFalse(self.state["stop"])
        self.row(0, "derive", pending=True)
        self.assertEqual(self.step()["derive", 0], (None, None, 0))
        self.assertEqual(self.state["revision"], 1)
        self.assertEqual(self.state["reviewable"], [])
        self.row(0, "derive")
        self.step()
        self.assertEqual(self.state["done"], [0])
        self.assertEqual(self.state["reviewable"], [0])
        self.row(0, "verify", pending=True)
        self.step()
        self.assertFalse(self.state["stop"])
        self.row(0, "verify")
        self.step()
        self.assertEqual(self.state["reviewed"], [0])
        self.assertTrue(self.state["stop"])
        self.step()
        self.assertEqual(self.state["revision"], 3)
        self.assertNotIn(QUESTION, str(self.state))

    def test_duplicate_fingerprint_keeps_original_owner_after_late_receipt(self):
        self.row(2, "propose", QUESTION+"\n"+QUESTION+"！\n"+OTHER)
        self.step()
        self.assertEqual(self.state["ready"], [8, 10])
        self.row(0, "propose", "1. "+QUESTION)
        self.step()
        self.assertEqual(self.state["ready"], [8, 10])
        self.assertEqual(self.state["revision"], 1)
        path = self.folder / "admission" / bridge.protocol.fingerprint(QUESTION)
        self.assertEqual(funding.read(path), dict(i=8, grant=self.folder.name))
        self.assertEqual(len(list(path.parent.iterdir())), 2)

    def test_invalid_receipts_and_rejections_do_not_authorize_review(self):
        self.row(0, "propose", QUESTION+"\n"+OTHER+"\n"+QUESTION+"甲\n"+QUESTION+"乙")
        self.row(1, "propose", QUESTION+"丙", mismatch=True)
        self.step()
        self.assertEqual(self.state["ready"], [0, 1, 2, 3])
        self.row(0, "derive", error=True)
        self.row(1, "derive", mismatch=True)
        self.row(2, "derive")
        self.step({("derive", 3), ("verify", 2)})
        self.assertEqual(self.state["done"], [0, 1, 2, 3])
        self.assertEqual(self.state["reviewable"], [2])
        self.assertEqual(self.state["reviewed"], [2])
        self.assertFalse(self.state["stop"])

    def test_held_breach_forces_stop_without_authorizing_review(self):
        self.row(0, "propose")
        self.step()
        self.row(0, "derive", held=True)
        entry = self.step()["derive", 0]
        self.assertEqual(entry[1:], (None, 1))
        self.assertTrue(self.state["stop"])
        self.assertEqual(self.state["reviewable"], [])

    def test_deadline_and_manual_stop(self):
        cutoff = self.cfg["expires"] - bridge.grant.RATE.timeout - 45
        self.step(now=cutoff-1)
        self.assertFalse(self.state["stop"])
        self.step(now=cutoff)
        self.assertTrue(self.state["stop"])
        self.stopped.return_value = True
        self.state["stop"] = False
        self.step(now=100)
        self.assertTrue(self.state["stop"])

    def test_duplicate_frames_blocked_dispatch_persisted_and_terminal_restart_ignored(self):
        self.row(0, "propose")
        self.finish_proposers()

        def submit(fn, *args):
            future = Future()
            future.set_result(fn(*args))
            return future

        def frame(shard, state):
            return dict(stopped=state["stop"], revision=state["revision"], derive=[0, 0, 2], verify=[0])

        # Complete mocked requests synchronously so the next poll always sees the rejection.
        pool = SimpleNamespace(submit=submit, map=map)
        sleeps = iter([None])
        clock = SimpleNamespace(time=lambda: 100, sleep=lambda delay: next(sleeps))
        with patch.object(bridge, "ThreadPoolExecutor", side_effect=lambda n: nullcontext(pool)), \
                patch.object(bridge, "time", clock), patch.object(bridge, "poll", side_effect=frame), \
                patch.object(bridge.grant, "call", return_value={"state":"blocked"}) as call, \
                patch("builtins.print"):
            bridge.bridge(self.folder, self.cfg)
            bridge.bridge(self.folder, self.cfg)
        call.assert_called_once_with(0, "derive")
        self.assertEqual(funding.read(self.folder/"dispatch-blocks.json"), [["derive", 0]])
        self.assertTrue(funding.read(self.folder/"queue-state.json")["stop"])
