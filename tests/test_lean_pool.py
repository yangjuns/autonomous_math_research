"""Both real queue and invoice stores with fabricated transport and cloud replies."""

from concurrent.futures import wait
from unittest import TestCase
from unittest.mock import patch

from lab.store import encode
from tests import test_pool_paper_impact as intake
from tests.test_lean_pool_content import AUDIT, DESIGN, DRAFT, FORM, LEAN
from tests.test_pool_billing import FINAL, SCREEN
from tools import lean_knowledge
from tools import lean_pool as pool
from tools import lean_pool_billing as billing
from tools import lean_pool_cloud as cloud


class Pipeline(TestCase):
    setUp = intake.PoolPapers.setUp
    record = intake.PoolPapers.record

    def prepare(self):
        self.record(DESIGN, SCREEN, DRAFT, FINAL)
        self.uid = self.sql(
            "SELECT uid FROM pool_jobs WHERE state='accepted'"
        ).fetchone()[0]
        self.enterContext(
            patch.object(billing.astra_access, "read_key", return_value="fixture")
        )
        self.send = self.enterContext(patch.object(billing.transport, "_request"))
        self.status = self.enterContext(
            patch.object(
                cloud,
                "status",
                return_value={"state": "waiting", "reason": "unregistered"},
            )
        )
        self.submit = self.enterContext(
            patch.object(cloud, "submit", return_value={"state": "waiting"})
        )
        self.s = pool.Scheduler()
        self.addCleanup(lambda: self.s.close())

    def dispatch(self, reply):
        self.send.return_value = (
            {
                "model": billing.RATE.model,
                "usage": {
                    "cost_nusd": 8000,
                    "input_tokens": 1,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                    "cache_write_tokens": 0,
                },
                "text": encode(reply).decode(),
            },
            8000,
            False,
        )
        self.s.sql("UPDATE lean_jobs SET retry=0")
        self.s.tick()
        self.assertEqual(len(self.s.pending), 1)
        self.assertFalse(wait(self.s.pending, timeout=4).not_done)
        self.s.harvest()

    def compiled(self):
        self.dispatch(FORM)
        self.assertEqual(pool.cloud_material(self.uid)["source"], LEAN)
        self.s.tick()
        self.submit.assert_called_once_with(self.uid)
        self.assertEqual(pool.snapshot()["queue"]["cloud"], 1)
        self.assertFalse(pool.verified())
        self.s.close()
        self.s = pool.Scheduler()
        self.status.return_value = {"state": "verified", "evidence": "c" * 64}

    def test_automatic_handoff_exact_source_and_tamper(self):
        self.prepare()
        self.compiled()
        self.dispatch(AUDIT)
        self.s.ingest()
        self.s.tick()
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(pool.snapshot()["totals"]["verified"], 1)
        (entry,) = pool.verified()
        self.assertEqual(entry["source"], LEAN)
        self.assertEqual(entry["claim"], DRAFT["claim"])
        self.status.return_value = {"state": "verified", "evidence": "b" * 64}
        self.assertFalse(pool.verified())
        self.status.return_value = {"state": "verified", "evidence": "c" * 64}
        self.s.sql("UPDATE lean_calls SET result='{}' WHERE stage='audit'")
        self.assertFalse(pool.verified())

    def test_affirmative_recheck_requires_all_original_receipts(self):
        from tools import research_flow

        self.prepare()
        self.compiled()
        self.dispatch(dict(AUDIT, proof=AUDIT["proof"] + "，无未证明依赖。"))
        self.assertEqual(pool.snapshot()["totals"]["failed"], 1)
        (entry,) = lean_knowledge.search()["items"]
        self.assertTrue(entry["rechecked"])
        self.assertEqual(entry["claim"], DRAFT["claim"])
        dashboard = research_flow.dashboard()
        self.assertEqual(dashboard["lean"]["totals"]["verified"], 1)
        self.assertEqual(dashboard["lean"]["totals"]["failed"], 0)
        self.assertEqual(dashboard["flow"]["events"][0]["stage"], "knowledge")
        self.status.return_value = {"state": "failed"}
        self.assertFalse(lean_knowledge.search()["items"])
        self.status.return_value = {"state": "verified", "evidence": "c" * 64}
        self.s.sql("UPDATE lean_calls SET result='{}' WHERE stage='formalize'")
        self.assertFalse(lean_knowledge.search()["items"])
        self.assertEqual(self.send.call_count, 2)

    def test_affirmative_suffix_never_cancels_other_objections(self):
        self.prepare()
        self.compiled()
        self.dispatch(
            dict(AUDIT, proof=AUDIT["proof"] + "，量词不一致，无未证明依赖。")
        )
        self.assertFalse(lean_knowledge.search()["items"])

    def test_failed_compilation_no_semantic_call(self):
        self.prepare()
        self.dispatch(FORM)
        self.status.return_value = {"state": "failed"}
        self.s.tick()
        self.assertEqual(self.send.call_count, 1)
        self.assertFalse(pool.verified())
        self.assertEqual(pool.snapshot()["totals"]["failed"], 1)

    def test_failed_audit_not_searchable(self):
        self.prepare()
        self.compiled()
        self.dispatch(dict(AUDIT, claim="退回"))
        self.assertFalse(pool.verified())
        self.assertEqual(pool.snapshot()["totals"]["failed"], 1)

    def test_pause_and_stale_reviewer_do_not_dispatch(self):
        self.prepare()
        pause = pool.home() / "PAUSE"
        pause.touch()
        self.s.tick()
        self.assertEqual(pool.snapshot()["queue"]["formalize"], 1)
        self.assertEqual(pool.snapshot()["state"], "paused")
        self.sql("DELETE FROM pool_calls WHERE operation_stage='review'")
        pause.unlink()
        self.s.tick()
        self.send.assert_not_called()
        self.submit.assert_not_called()

    def test_bad_source_no_vm(self):
        self.prepare()
        self.dispatch(dict(FORM, proof=LEAN.replace("exact", "sorry")))
        self.s.tick()
        self.assertFalse(pool.verified())
        self.submit.assert_not_called()
        self.assertEqual(pool.snapshot()["totals"]["failed"], 1)


class SignedPipeline(TestCase):
    """Only the Responses transport and the GCE command boundary are faked."""

    from tests import test_lean_demand as vm
    from tests import test_lean_pool_cloud as workers

    setUpClass = classmethod(vm.VerifierTest.setUpClass.__func__)
    instance = vm.VerifierTest.instance
    frame = workers.PoolTests.frame
    record = intake.PoolPapers.record
    dispatch = Pipeline.dispatch

    def test_two_invoices_signed_order_and_private_knowledge(self):
        from tools import lean_knowledge, lean_queue_refill

        self.vm.VerifierTest.setUp(self)
        self.groups.clear()
        intake.PoolPapers.setUp(self)
        self.record(DESIGN, SCREEN, DRAFT, FINAL)
        self.enterContext(
            patch.object(billing.astra_access, "read_key", return_value="fixture")
        )
        self.send = self.enterContext(patch.object(billing.transport, "_request"))
        self.s = pool.Scheduler()
        self.addCleanup(self.s.close)
        self.dispatch(FORM)
        self.s.tick()
        self.assertFalse(lean_knowledge.search()["items"])
        self.assertEqual(lean_queue_refill.backlog()["planned"], 1)
        self.assertEqual(lean_queue_refill.refill()["state"], "done")
        self.assertFalse(lean_knowledge.search()["items"])
        self.dispatch(AUDIT)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.calls.count("create"), 1)
        self.assertEqual(self.calls.count("delete"), 1)
        self.assertEqual(self.calls.count("add-metadata"), 1)
        (entry,) = lean_knowledge.search()["items"]
        self.assertEqual(entry["kind"], "lean_counterexample")
        self.assertEqual(lean_queue_refill.refill()["state"], "empty")
