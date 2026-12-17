"""The disposable controller with synthetic approved work and an offline GCE boundary."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import zlib

from lab.store import digest, encode
from tools import lean_demand as d
from tools import lean_queue_worker as worker
from tools import lean_queue_refill as refill


class VerifierTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.old = Path(tmp).resolve()
        signing = cls.old / "clock-agent"
        signing.mkdir()
        key = signing / "private.pem"
        d.old._openssl("genpkey","-algorithm","RSA","-pkeyopt","rsa_keygen_bits:2048","-out",key)
        key.chmod(0o600)
        public = d.old._openssl("pkey","-in",key,"-pubout")
        cls.install = dict(authority=digest(public), excluded=[])
        d.save(cls.old/"cpu-stopped.json", dict(instance="88",at=280.0))

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.lab = Path(tmp).resolve()
        self.root = self.lab/"cloud-trial"
        self.root.mkdir()
        self.enterContext(patch.object(d.vm,"ROOT",self.root))
        self.enterContext(patch.object(d.shift,"LAB",self.lab))
        self.operations = self.enterContext(patch.object(d.vm,"_command",return_value="[]"))
        self.enterContext(patch.object(d.vm,"_instance",side_effect=self.instance))
        base = dict(cli="/fake",project="example",zone=d.vm.ZONE,machine=d.MACHINE)
        self.enterContext(patch.object(d.old,"_lease",return_value=(self.old,base,dict(instance_id="88",started=100))))
        self.seal = dict(instance="88",completed=49)
        self.state = dict(resident=self.seal, orders=[], state="retired",stopped=280.0)
        d.save(d.handoff.path(),self.state)
        self.task = d.sources.catalog()[0]
        self.groups = {self.task["source"]:[self.task]}
        self.enterContext(patch.object(d.handoff,"sealed",side_effect=lambda *_:
            (self.seal,self.install,{k:v.copy() for k,v in self.groups.items()})))
        self.proof = self.lab/"proof.json"
        self.enterContext(patch.object(d.mission,"PROOF",self.proof))
        d.save(self.proof, dict(reviews=[dict(at=150)]))
        self.calls = []
        self.metadata = None
        self.fault = None

    def instance(self, plan, command, *args, **opts):
        self.calls.append(command)
        self.assertEqual(plan["project"],"example")
        self.assertEqual(plan["machine"],d.MACHINE)
        self.assertEqual(plan["minutes"],10)
        folder = self.root/digest(encode(plan))
        job = d._read(folder/"job.json")
        if command == "create":
            self.assertEqual(d._read(d.handoff.path())["orders"],[folder.name])
            self.assertEqual(job["authorized_usd"],1)
            for arg in ["--no-service-account","--instance-termination-action=DELETE",
                        "--max-run-duration=10m","--boot-disk-auto-delete"]:
                self.assertIn(arg,args)
            if self.fault == "create":
                raise subprocess.TimeoutExpired("create",1)
            return json.dumps(dict(id="91",name=plan["name"]))
        if command=="describe":
            if args[0]=="--format=value(id)":
                return "91" if self.fault!="recycled" else "99"
            if self.fault=="describe":
                raise subprocess.TimeoutExpired("describe",1)
            attrs = {"block-project-ssh-keys":"TRUE","startup-script":plan["script"]}
            if self.metadata:
                attrs[d.queue.ATTRIBUTE] = self.metadata
            date = lambda ts: datetime.fromtimestamp(ts,timezone.utc).isoformat()
            deadline = date(job["expires"] + (900 if self.fault=="deadline" else 1))
            return json.dumps(dict(id="91",status="RUNNING",name=plan["name"],machineType=d.MACHINE,
                                   lastStartTimestamp=date(job["started"]),metadata=dict(items=[
                                       dict(key=k,value=v) for k,v in attrs.items()]),
                                   scheduling=dict(instanceTerminationAction="DELETE",maxRunDuration=dict(seconds=600)),
                                   resourceStatus=dict(scheduling=dict(terminationTimestamp=deadline))))
        if command=="get-serial-port-output":
            if not self.metadata:
                if self.fault=="boot":
                    raise subprocess.TimeoutExpired("serial",1)
                if self.fault=="startup":
                    return "LEAN_QUEUE_ERROR_V1 "+plan["deployment"]
                if self.fault=="review":
                    d.save(self.proof,dict(reviews=[dict(at=151)]))
                return "LEAN_READY_V1 "+plan["deployment"]+" 91"
            if self.fault=="interrupted":
                raise subprocess.TimeoutExpired("collect",1)
            return self.frame(plan,folder/job["run"])
        if command=="add-metadata":
            self.assertIsNone(self.metadata)
            self.assertEqual(job["state"],"sent")
            self.metadata = Path(args[0].split("=",2)[2]).read_text()
            if self.fault=="ambiguous":
                raise subprocess.TimeoutExpired("send",1)
            return ""
        if command=="delete":
            if job["state"] != "boot_failed":
                self.assertTrue((folder/job["run"]/"receipt.json").is_file())
                self.assertEqual(job["state"],"received")
            if self.fault=="lost_delete":
                raise subprocess.TimeoutExpired("delete",1)
            return ""
        self.fail(command)

    def frame(self, plan, path):
        accepted = d._read(path/"sent.json")["at"]
        ident = worker.task_id(self.task)
        result = worker._receipt(self.task,"verified","ok",worker._expected(self.task))
        if self.fault=="failed":
            result = worker._receipt(self.task,"timeout","timeout")
        ended = [dict(id=ident,start=accepted,end=time.time(),result=result)]
        data = dict(run=path.name, deployment=plan["deployment"],accepted=accepted,at=time.time(),
                    order=digest(self.metadata.encode()),active=[],ended=ended)
        if self.fault=="tampered":
            data["order"] = "f"*64
        if self.fault=="missing":
            data.update(ended=[],active=[dict(id=ident,start=accepted)])
        raw = encode(data)
        return ("LEAN_QUEUE_V1 "+digest(raw)+" "+d.old._b64(zlib.compress(raw))+
                "\nLEAN_QUEUE_BLOCKED_V1 "+plan["deployment"]+" 91")

    def test_preview_and_idle_are_local(self):
        self.assertEqual(refill.backlog()["planned"],1)
        self.groups.clear()
        self.assertEqual(refill.refill()["state"],"empty")
        self.assertEqual(self.calls,[])
        self.operations.assert_not_called()

    def test_collect_only_never_sends_even_if_ready(self):
        self.fault="boot"
        self.assertEqual(refill.refill()["state"],"blocked")
        self.fault=None
        calls=self.calls.copy()
        self.assertEqual(d.run(execute=True,collect_only=True)["reason"],"booting")
        self.assertEqual(self.calls,calls)
        self.assertEqual(refill.refill()["state"],"empty")
        self.assertEqual(self.calls.count("add-metadata"),1)

    def test_resume_create_with_known_id_never_recreates(self):
        self.fault="describe"
        self.assertEqual(refill.refill()["state"],"blocked")
        self.fault=None
        self.assertEqual(d.run(execute=True,collect_only=True)["reason"],"creating")
        self.assertEqual(refill.refill()["state"],"empty")
        for command in ("create","add-metadata","delete"):
            self.assertEqual(self.calls.count(command),1)

    def test_boot_error_disposes_before_dispatch(self):
        self.fault="startup"
        self.assertEqual(refill.refill()["reason"],"failed")
        self.assertNotIn("add-metadata",self.calls)
        self.assertEqual(self.calls.count("delete"),1)

    def test_lost_delete_needs_exact_matching_provider_evidence(self):
        self.fault="lost_delete"
        self.assertEqual(refill.refill()["reason"],"received")
        _,plan,job=d._invoice(d._read(d.handoff.path())["orders"][0])
        op=dict(targetLink=f"/projects/example/zones/{d.vm.ZONE}/instances/{plan['name']}",
                operationType="delete",status="DONE",endTime=datetime.now(timezone.utc).isoformat())
        self.fault="recycled"
        self.operations.return_value=json.dumps([dict(op,targetId="99")])
        self.assertEqual(refill.refill()["reason"],"received")
        self.operations.return_value=json.dumps([dict(op,targetId=job["instance_id"])])
        self.assertEqual(refill.refill()["state"],"empty")
        for command in ("create","add-metadata","delete"):
            self.assertEqual(self.calls.count(command),1)

    def test_missing_order_in_restored_switch_blocks_launch(self):
        self.assertEqual(refill.refill()["state"],"done")
        d.save(d.handoff.path(),self.state)
        self.assertEqual(refill.refill()["state"],"blocked")
        self.assertEqual(self.calls.count("create"),1)

    def test_rejected_draft_is_not_a_dispatch(self):
        with patch.object(d.shift,"claim",side_effect=d.shift.Limit("denied")):
            self.assertEqual(refill.refill()["state"],"blocked")
        self.assertEqual(self.calls,[])
        self.assertEqual(refill.backlog()["state"],"ready")
        draft,=self.root.glob("*/plan.json")
        grant={"claims":{"cloud-trial/"+draft.parent.name:10**9}}
        with patch.object(d.shift,"active",return_value=grant):
            self.assertEqual(refill.backlog()["state"],"blocked")
        self.assertEqual(refill.refill()["state"],"done")
        self.assertEqual(self.calls.count("create"),1)

    def test_retired_sync_does_not_contact_vm(self):
        d.sync.sync()
        self.assertEqual(self.calls,[])
        self.operations.assert_not_called()

    def test_watch_verifies_receipts_and_both_service_actions(self):
        from tools import lean_watch
        armed = time.time()
        with patch.dict(d.os.environ, MATH_LEAN_REFILL_SERVICE="1", INVOCATION_ID="b"*32):
            self.assertEqual(refill.refill()["state"],"done")
        key, = d._read(d.handoff.path())["orders"]
        folder,plan,job = d._invoice(key)
        self.assertEqual(job["create_service"],job["delete_service"])
        ops = dict(id="91",insert=(job["started"],job["started"]),
                   delete=(job["delete_requested"],job["ended"]),absent=True)
        calls = self.calls.copy()
        def check():
            report = dict(previous=[], armed=armed)
            with patch.object(lean_watch,"operations",return_value=ops):
                lean_watch.observe(report,time.time()+180)
            return report
        report = check()
        self.assertEqual(report["status"],"passed")
        self.assertEqual(report["verified"],1)
        self.assertTrue(report["finished"])
        ops["absent"] = False
        self.assertEqual(check()["status"],"review")
        ops["absent"] = True
        d.save(folder/"job.json",dict(job,delete_service=None))
        self.assertEqual(check()["status"],"released")
        d.save(folder/"job.json",dict(job,create_service=None))
        self.assertEqual(check()["status"],"released")
        d.save(folder/"job.json",job)
        (folder/job["run"]/"receipt.json").unlink()
        with self.assertRaises(ValueError):
            check()
        self.assertEqual(self.calls,calls)

    def test_success_is_sealed_before_delete_and_cannot_relaunch(self):
        self.assertEqual(refill.refill()["state"],"done")
        self.assertEqual(refill.refill()["state"],"empty")
        for op in ("create","delete","add-metadata"):
            self.assertEqual(self.calls.count(op),1)
        self.assertEqual(refill.backlog()["completed"],50)
        p, = self.root.glob("*/[a-f0-9]*/receipt.json")
        p.write_text("{}")
        self.assertEqual(refill.refill()["state"],"blocked")
        self.assertEqual(self.calls.count("create"),1)

    def test_lost_create_never_retried(self):
        self.fault="create"
        for _ in range(2):
            self.assertEqual(refill.refill()["state"],"blocked")
        self.assertEqual(self.calls,["create"])

    def test_timed_out_submission_is_collected_without_resubmitting(self):
        self.fault="ambiguous"
        self.assertEqual(refill.refill()["state"],"done")
        self.assertEqual(self.calls.count("add-metadata"),1)

    def test_collect_after_controller_restart(self):
        self.fault="interrupted"
        self.assertEqual(refill.refill()["state"],"blocked")
        self.fault=None
        self.assertEqual(d.run(execute=True,collect_only=True)["state"],"empty")
        for op in ("create","delete","add-metadata"):
            self.assertEqual(self.calls.count(op),1)

    def test_failed_lean_has_no_credit_and_is_cleaned_up(self):
        self.fault="failed"
        self.assertEqual(refill.refill()["state"],"blocked")
        self.assertIn("delete",self.calls)
        self.assertEqual(refill.refill()["reason"],"failed")
        self.assertEqual(self.calls.count("create"),1)

    def test_wrong_order(self):
        self.fault="tampered"
        self.assertEqual(refill.refill()["reason"],"unresolved")
        self.assertNotIn("delete",self.calls)
        self.assertEqual(refill.refill()["reason"],"unresolved")

    def test_missing_receipt_never_claimed_or_replayed(self):
        self.fault="missing"
        for _ in range(2):
            self.assertEqual(refill.refill()["reason"],"unresolved")
        self.assertEqual(self.calls.count("add-metadata"),1)
        self.assertNotIn("delete",self.calls)

    def test_approved_vm_deadline_required(self):
        self.fault="deadline"
        self.assertEqual(refill.refill()["state"],"blocked")
        self.assertNotIn("add-metadata",self.calls)

    def test_approval_stale_or_changed_at_boot(self):
        self.fault="review"
        self.assertEqual(refill.refill()["state"],"blocked")
        self.assertNotIn("add-metadata",self.calls)

    def test_recycled_name_is_not_deleted(self):
        self.fault="recycled"
        self.assertEqual(refill.refill()["state"],"blocked")
        self.assertNotIn("delete",self.calls)

    def test_stop_before_claim_and_unresolved_handoff(self):
        pause = self.lab/"STOP"
        pause.touch()
        self.assertEqual(refill.refill()["state"],"blocked")
        pause.unlink()
        d.save(d.handoff.path(),dict(self.state,state="stopping"))
        self.assertEqual(refill.refill()["state"],"blocked")
        self.assertFalse(self.calls)
