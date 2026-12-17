"""Real signed order, fake GCE API and temporary ledgers. Never invokes Lean."""

import sys
import time
import unittest
import zlib
from types import SimpleNamespace
from unittest.mock import patch

from lab.store import digest, encode
from tests import test_lean_demand as fixtures
from tools import lean_demand as d
from tools import lean_pool_cloud as pool
from tools import lean_queue_worker as worker

A, B = "a" * 64, "b" * 64


def material(uid, value):
    return {
        "uid": uid,
        "grant": "c" * 64,
        "evidence": digest(uid.encode()),
        "source": "set_option autoImplicit false\nnamespace Pool\n"
        f"theorem result : Nat.succ {value} = {value + 1} := by\n  rfl\nend Pool\n",
        "scope": {
            "goal": "P vs NP",
            "reviewed_at": 150,
            "question": "测试范围",
            "connection": "测试关联",
            "stop": "一次",
        },
    }


class PoolTests(unittest.TestCase):
    # Share the existing controller fixture, including real ephemeral signing keys.
    setUpClass = classmethod(fixtures.VerifierTest.setUpClass.__func__)
    instance = fixtures.VerifierTest.instance

    def setUp(self):
        fixtures.VerifierTest.setUp(self)
        self.groups.clear()
        self.materials = {A: material(A, 1), B: material(B, 2)}
        from tools import lean_pool_cloud

        provider = SimpleNamespace(cloud_material=lambda uid: self.materials[uid])
        self.enterContext(patch.dict(sys.modules, {"tools.lean_pool": provider}))
        self.enterContext(patch("tools.lean_pool", provider, create=True))
        self.assertIs(lean_pool_cloud, pool)

    def frame(self, plan, path):
        accepted = d._read(path / "sent.json")["at"]
        ended = []
        for task in plan["tasks"]:
            result = worker._inspect(task, worker._expected(dict(task, axioms=[])))
            if self.fault == task["source"]:
                result = worker._receipt(task, "timeout", "timeout")
            ended.append(
                {
                    "id": worker.task_id(task),
                    "start": accepted,
                    "end": time.time(),
                    "result": result,
                }
            )
        data = {
            "run": path.name,
            "deployment": plan["deployment"],
            "accepted": accepted,
            "at": time.time(),
            "order": digest(self.metadata.encode()),
            "active": [],
            "ended": ended,
        }
        raw = encode(data)
        return "LEAN_QUEUE_V1 " + digest(raw) + " " + d.old._b64(zlib.compress(raw))

    def test_real_signature_and_idempotent_readback(self):
        self.assertEqual(pool.status(A)["reason"], "unregistered")
        self.assertEqual(pool.submit(A)["state"], "waiting")
        pool.submit(A)
        self.assertEqual(d.run()["planned"], 1)
        self.assertEqual(self.calls, [])
        self.assertEqual(d.refill.refill()["state"], "done")
        first = pool.status(A)
        self.assertEqual(first["state"], "verified")
        self.assertRegex(first["evidence"], "^[0-9a-f]{64}$")
        pool.submit(A)
        self.assertEqual(pool.status(A), first)
        self.assertEqual(d.refill.refill()["state"], "empty")
        for command in ("create", "delete", "add-metadata"):
            self.assertEqual(self.calls.count(command), 1)
        self.materials[A]["source"] = self.materials[B]["source"]
        self.assertEqual(pool.status(A)["state"], "blocked")
        with self.assertRaises(ValueError):
            pool.submit(A)

    def test_duplicate_different_review_same_text(self):
        pool.submit(A)
        self.materials[B]["source"] = self.materials[A]["source"]
        self.assertEqual(pool.submit(B)["reason"], "duplicate")
        self.assertEqual(d.run()["planned"], 1)
        self.assertEqual(self.calls, [])

    def test_mixed_compile_failure_separated(self):
        self.fault = A
        pool.submit(A)
        pool.submit(B)
        summary = d.refill.refill()
        self.assertEqual((summary["failed"], summary["completed"]), (1, 50))
        self.assertEqual(pool.status(A)["state"], "failed")
        self.assertEqual(pool.status(B)["state"], "verified")
        self.assertEqual(d.refill.refill()["state"], "empty")
        self.assertEqual(self.calls.count("delete"), 1)
        uid = "d" * 64
        self.materials[uid] = material(uid, 3)
        pool.submit(uid)
        self.assertEqual(d.run()["planned"], 1)

    def test_no_credit_until_readback_and_cleanup(self):
        pool.submit(A)
        self.fault = "interrupted"
        self.assertEqual(d.refill.refill()["state"], "blocked")
        self.assertEqual(pool.status(A)["state"], "busy")
        self.fault = None
        self.assertEqual(d.run(execute=True, collect_only=True)["state"], "empty")
        self.assertEqual(pool.status(A)["state"], "verified")
        self.assertEqual(self.calls.count("add-metadata"), 1)
        (file,) = self.root.glob("*/[a-f0-9]*/receipt.json")
        row = d._read(file)
        row["ended"][0]["result"]["axioms"] = ["sorryAx"]
        d.save(file, row)
        self.assertEqual(pool.status(A)["state"], "blocked")
        self.assertEqual(d.refill.refill()["state"], "blocked")
        self.assertEqual(self.calls.count("create"), 1)

    def test_changed_source_or_pause_prevents_cloud_cost(self):
        pool.submit(A)
        marker = self.lab / "lean-pool/PAUSE"
        marker.parent.mkdir()
        marker.touch()
        self.assertEqual(d.refill.refill()["state"], "blocked")
        marker.unlink()
        self.materials[A]["evidence"] = "f" * 64
        self.assertEqual(d.refill.refill()["state"], "blocked")
        self.assertFalse(self.calls)

    def test_missing_material_does_not_poison_new_inputs(self):
        pool.submit(A)
        pool.submit(B)
        del self.materials[A]
        self.assertEqual(d.refill.refill()["dispatched"], 1)
        self.assertEqual(pool.status(A)["state"], "blocked")
        self.assertEqual(pool.status(B)["state"], "verified")
        self.assertEqual(d.refill.refill()["state"], "blocked")
        self.assertEqual(self.calls.count("create"), 1)

    def test_paused_during_boot_releases_without_send_or_relaunch(self):
        pool.submit(A)
        self.fault = "boot"
        self.assertEqual(d.refill.refill()["state"], "blocked")
        self.fault = None
        marker = self.lab / "lean-pool/PAUSE"
        marker.parent.mkdir()
        marker.touch()
        self.assertEqual(d.refill.refill()["cancelled"], 1)
        marker.unlink()
        self.assertEqual(d.refill.refill()["state"], "empty")
        self.assertEqual(pool.status(A)["state"], "failed")
        self.assertEqual(self.calls.count("create"), 1)
        self.assertEqual(self.calls.count("delete"), 1)
        self.assertNotIn("add-metadata", self.calls)

    def test_invalid_or_stale_not_registered(self):
        self.materials[A]["source"] = self.materials[A]["source"].replace(
            "rfl", "sorry"
        )
        self.materials[B]["scope"]["reviewed_at"] = 151
        for uid in (A, B, "../"):
            with self.assertRaises(ValueError):
                pool.submit(uid)
        self.assertEqual(d.refill.refill()["state"], "empty")
        self.assertFalse(self.calls)

    def test_only_standard_axiom_subsets_bound_to_exact_output(self):
        pool.submit(A)
        (task,) = pool.catalog([])
        for deps in ([], ["propext"], ["propext", "Quot.sound"], list(worker.AXIOMS)):
            raw = worker._expected(dict(task, axioms=deps))
            result = worker._inspect(task, raw)
            self.assertEqual(result["axioms"], deps)
            self.assertTrue(worker.validate(task, result))
            self.assertFalse(worker.validate(task, dict(result, axioms=["unsafe"])))
            self.assertEqual(worker._inspect(task, raw + b"extra")["state"], "failed")
        bad = worker._expected(dict(task, axioms=["sorryAx"]))
        self.assertEqual(worker._inspect(task, bad)["state"], "failed")
        pinned = dict(task, target="Original.theorem")
        self.assertEqual(
            worker._inspect(pinned, worker._expected(dict(pinned, axioms=[])))["state"],
            "failed",
        )
