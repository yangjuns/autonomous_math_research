"""Read-only dashboards must not dispatch work or turn old receipts into activity."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import funding
from lab import shift
from tools import workflow, growth_study as study, institute_patrol as patrol


class Workflow(unittest.TestCase):
    def test_proposal_is_rederived_from_fresh_same_batch_history(self):
        batch = dict(state="active", independent=True, first_sent=870, at=990,
                     total=10, drafts=3, reviews=1, active=9, peak=10,
                     failed=0, held=0, inadmissible=0)
        with tempfile.TemporaryDirectory() as temp, patch.object(shift, "LAB", Path(temp)), \
                patch.object(workflow.verification_sync, "display", return_value=None), \
                patch("tools.experiment_status.summary", return_value=None), \
                patch("tools.analysis_status.summary", return_value=None), \
                patch("tools.separation_status.summary", side_effect=lambda now: batch.copy()):
            folder = shift.LAB / "night-watch"
            folder.mkdir()
            row = dict(at=1000, research=0, separation=batch.copy())
            funding.save(folder/"organization.json",
                         dict(at=1000, history=[row], proposal={"action": "private-note"}))
            current = workflow.snapshot(1005)["capacity_review"]
            self.assertEqual(current["proposal"]["samples"], 1)
            self.assertIn("云机研究 0 人", current["proposal"]["finding"])
            self.assertNotIn("private-note", str(current))
            self.assertNotIn("proposal", workflow.snapshot(1160)["capacity_review"])
            batch.update(at=1003)
            self.assertIn("proposal",workflow.snapshot(1005)["capacity_review"])
            batch.update(reviews=2,active=8,last_receipt=1002)
            self.assertNotIn("proposal",workflow.snapshot(1005)["capacity_review"])
            batch = row["separation"].copy()
            batch.update(first_sent=1002, at=1004)
            self.assertNotIn("proposal", workflow.snapshot(1005)["capacity_review"])
            batch.update(state="ready", active=0, drafts=0,reviews=0,peak=0,first_sent=None,at=910)
            row["separation"] = batch.copy()
            funding.save(folder/"organization.json",dict(at=1000,history=[row]))
            self.assertIn("proposal", workflow.snapshot(1005)["capacity_review"])
            batch.update(at=1004)
            self.assertNotIn("proposal",workflow.snapshot(1005)["capacity_review"])

    def test_patrol_separates_stopped_maintenance_from_new_backlog(self):
        x = dict(active=0, queued=51, live=False, drained=False, maintenance=True, stopped=True)
        self.assertEqual(patrol.issue({"experiments":x}), "intake")
        x.update(seats=12, queue=dict(ready=51, busy=12, reviewing=2))
        self.assertEqual(patrol.issue({"experiments":x}), "maintenance_leases")
        x["queue"]["busy"] = 0
        self.assertEqual(patrol.issue({"experiments":x}), "intake")
        x.update(stopped=False)
        self.assertEqual(patrol.issue({"experiments":x}), "maintenance")

    def test_patrol_uses_reported_capacity_and_counts_leases_separately(self):
        x = dict(active=12, queued=51, live=True, drained=False, seats=12, queue=dict(ready=51, busy=12))
        self.assertEqual(patrol.issue({"experiments":x}), "search")
        x.update(seats=120)
        self.assertEqual(patrol.issue({"experiments":x}), "worker_pool")
        x["queue"]["busy"] = 120
        self.assertEqual(patrol.issue({"experiments":x}), "leases")
        x.update(active=120)
        self.assertEqual(patrol.issue({"experiments":x}), "search")
        x.update(active=0, queued=0, queue=dict(ready=0, busy=0, reviewing=5))
        self.assertEqual(patrol.issue({"experiments":x}), "pending_review")
        x.update(live=False)
        self.assertEqual(patrol.issue({"experiments":x}), "offline")

    def test_drained_search_and_stale_search_do_not_claim_activity(self):
        x = dict(active=0, queued=0, live=False, drained=True)
        self.assertEqual(patrol.issue({"experiments":x}), "drained")
        self.assertIn("结束", workflow.actions(None,x,0)[0])
        x.update(drained=False)
        self.assertEqual(patrol.issue({"experiments":x}), "offline")
        self.assertIn("过期", workflow.actions(None,x,None)[0])
        x.update(live=True, active=12, queued=8)
        self.assertEqual(patrol.issue({"experiments":x}), "search")
        self.assertIn("8 项", workflow.actions({"held":2},x,12)[0])

    def test_study_receipts_and_one_time_approval(self):
        now=1797417804
        with tempfile.TemporaryDirectory() as temp, patch.object(shift, "LAB", Path(temp)):
            self.assertIsNone(workflow.growth(now))
            # Fixture for the specific, closed set of supplemental invoices.
            claims = {"cloud-trial/"+key*64 : n*10**9 for key,n in (("a",60),("b",40))}
            base = dict(start=1797414204,end=1797502256,extension="pro-review-20261216",
                        cap_nusd=916*10**9,claims=claims)
            for field,key in zip(("cloud_verification","verification_30cpu"),claims):
                base[field]=dict(invoice=key,cap_nusd=claims[key])
            funding.save(shift.LAB/"shift-budget.json",base)
            now=base["start"]+3600
            result=dict(text='{"claim":"待证","proof":"测试","limit":"无"}', model=study.RATE.model,
                        usage=dict(cost_nusd=1000))
            store = study.Store
            with patch("time.time",return_value=now), patch.object(study,"Store",lambda p:store(p,clock=lambda:now)), patch.object(study.astra_access,"read_key",return_value="test-only-credential"), \
                    patch.object(study,"_request",return_value=(result,1000,False)) as send:
                study.activate(now,base["end"])
                with self.assertRaises(PermissionError):
                    study.activate(now,base["end"])
                self.assertEqual(shift.total_limit(shift.active()),1031*10**9)
                self.assertEqual(study.call(0,"audit")["state"], "blocked")
                for stage in ("draft","draft","audit","audit"):
                    self.assertEqual(study.call(0,stage)["state"], "done")
                summary=workflow.growth(now)
                self.assertEqual((summary["active"],summary["drafts"],summary["reviews"]), (0,1,1))
                self.assertEqual(send.call_count,2)
                self.assertNotIn("测试",str(summary))
                self.assertEqual(study.call(10,"draft")["state"], "blocked")
