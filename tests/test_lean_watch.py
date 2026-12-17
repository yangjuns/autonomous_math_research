"""The one-run monitor only reads the provider and never assumes missing evidence is success."""
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import lean_watch as watch, lean_watch_notify
from lab.store import encode


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.gcloud = self.enterContext(patch.object(watch.cost_usage, "_gcloud"))
        self.enterContext(patch.object(watch.demand.vm, "_instance", side_effect=AssertionError))
        self.notify = self.enterContext(patch.object(lean_watch_notify,"notify",return_value=True))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(watch.demand.vm,"ROOT",self.root))
        self.enterContext(patch.object(watch,"REPORT",self.root/"report.json"))
        self.plan = dict(project="test", zone="here", name="job")
        self.job = dict(started=1000,instance_id="88")
        self.report = dict(armed=999,previous=[],status="waiting",notifications=[])
        self.write([])
        self.created = self.operation("insert",1010)
        self.deleted = self.operation("delete",1090)

    def write(self, orders):
        watch.demand.save(watch.demand.handoff.path(),dict(orders=orders))

    def operation(self, kind, at):
        def stamp(t):
            return datetime.fromtimestamp(t,timezone.utc).isoformat()
        return dict(targetId="88",targetLink="https://example/projects/test/zones/here/instances/job",
                    operationType=kind,status="DONE",insertTime=stamp(at-5),endTime=stamp(at))

    def test_exact_receipts_and_absence_required(self):
        self.gcloud.side_effect = [encode([self.deleted,self.created]),b"[]"]
        result = watch.operations(self.plan,self.job)
        self.assertEqual(result,dict(id="88",insert=(1005,1010),delete=(1085,1090),absent=True))
        self.assertEqual([call.args[:3] for call in self.gcloud.call_args_list],
                         [("compute","operations","list"),("compute","instances","list")])

    def test_reused_name_wrong_zone_and_error_are_not_proof(self):
        self.gcloud.return_value=encode([self.created,dict(self.deleted,targetId="89"),
            dict(self.deleted,targetLink=self.deleted["targetLink"].replace("here","other")),
            dict(self.deleted,error={"message":"failed"}),dict(self.deleted,status="PENDING")])
        self.assertNotIn("delete",watch.operations(self.plan,self.job))
        self.assertEqual(self.gcloud.call_count,1)

    def test_missing_id_cannot_combine_two_instances(self):
        self.gcloud.return_value=encode([self.created,dict(self.deleted,targetId="89")])
        with self.assertRaises(ValueError):
            watch.operations(self.plan,dict(started=1000))

    def test_running_instance_or_failed_lookup_does_not_confirm_removal(self):
        rows=encode([self.created,self.deleted])
        self.gcloud.side_effect=[rows,encode([dict(id="88",status="RUNNING")]),
                                 rows,subprocess.TimeoutExpired("list",30)]
        self.assertFalse(watch.operations(self.plan,self.job)["absent"])
        with self.assertRaises(subprocess.TimeoutExpired):
            watch.operations(self.plan,self.job)

    def test_waiting_is_local_and_alerts_once_on_stalled_launch(self):
        with patch.object(watch.demand,"run",return_value={"state":"ready"}) as preview, \
             patch.object(watch.subprocess,"run",return_value=subprocess.CompletedProcess([],0,"active\nactive")):
            watch.tick(self.report)
            self.assertEqual(self.report["status"],"waiting")
            self.report.update(ready_since=1000,checked_queue=1000)
            watch.tick(self.report)
            watch.tick(self.report)
            preview.assert_called_with()
        self.gcloud.assert_not_called()
        self.notify.assert_called_once_with("review")
        self.assertFalse(self.report.get("finished"))

    def test_pin_first_even_when_two_invoices_have_arrived(self):
        self.write(["first","second"])
        with patch.object(watch.demand,"_resident",side_effect=ValueError):
            watch.tick(self.report)
        self.assertEqual(self.report["invoice"],"first")
        self.write(["second"])
        with self.assertRaises(ValueError):
            watch.observe(self.report,1200)
        self.gcloud.assert_not_called()

    def test_notification_retry_does_not_repeat_evidence_or_cloud_queries(self):
        self.report.update(status="passed",detail="complete",finished=True)
        self.notify.side_effect=[False,True]
        with patch.object(watch,"observe",side_effect=AssertionError):
            for _ in range(3):
                watch.tick(self.report)
        self.assertEqual(self.notify.call_count,2)
        self.assertEqual(watch._read(watch.REPORT)["notifications"],["passed"])
        self.gcloud.assert_not_called()
