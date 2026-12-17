"""Offline admission, scheduling and restart checks with synthetic SQLite ledgers."""
from concurrent.futures import Future
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import funding
from lab import shift
from lab.store import Store, digest, encode
from tools import analysis_formal_service as service


class FormalServiceTest(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.now = 100
        self.enterContext(patch.object(service, "time", SimpleNamespace(
            time=lambda: self.now, monotonic=lambda: self.now)))
        self.stop = self.enterContext(patch.object(service.growth_study, "_stopped", return_value=False))
        self.halt = Event()
        self.inputs = []
        for index, controller in enumerate(service.SOURCES):
            plan = dict(index=index)
            key = digest(encode(plan))
            folder = self.lab/"funding"/key
            store = Store(folder/"trial")
            self.addCleanup(store.db.close)
            self.inputs.append(store)
            funding.save(folder/"plan.json", plan)
            funding.save(self.lab/controller.POINTER, key)
        self.folder = self.lab/"funding"/("f"*64)
        self.store = Store(self.folder/"trial")
        self.addCleanup(self.store.db.close)
        self.path = self.folder/"formal-state.json"
        self.plan = dict(expires=2000, source="a"*64)
        self.sent = []
        self.grant = SimpleNamespace(
            WORKERS=30, MAX_CALLS=480, RATE=SimpleNamespace(bound=10, timeout=900),
            operation=lambda i, stage: f"{i}-{stage}",
            protocol=SimpleNamespace(source=lambda: self.plan["source"]),
            _body=Mock(return_value=b"mock"), call=Mock(side_effect=self.reply))

    def upstream(self, i, *, stage="verify", active=False, breach=0):
        source, index = divmod(i, 120)
        controller = service.SOURCES[source]
        self.inputs[source].sql("INSERT INTO model_calls VALUES (?,?,?,?,?,?,?)",
                                (controller.operation(index, stage), "input", controller.RATE.bound,
                                 None if active else "answer", None if active else 1,
                                 None if active else self.now-1, breach))

    def formal(self, i, stage="formalize", *, active=False, held=False):
        op = self.grant.operation(i, stage)
        self.store.sql("INSERT INTO model_calls VALUES (?,?,?,?,?,?,?)",
                       (op, "input", 10, None if active else "answer",
                        None if active or held else 1, None if active else self.now, int(held)))
        self.store.sql("INSERT INTO history(attempt,at,outcome) VALUES (?,?,'started')", (op, self.now-1))
        if active:
            self.store.sql("INSERT INTO cohort_leases VALUES (?,?,?,?)", (op, "cohort", op, self.now+930))

    def reply(self, i, stage):
        self.assertIn(self.grant.operation(i, stage), funding.read(self.path)["issued"])
        self.sent.append((i, stage, self.now))
        self.formal(i, stage)
        return dict(state="done")

    def drive(self, seconds=10, after_wait=None):
        def submit(fn, *args):
            future = Future()
            future.set_result(fn(*args))
            return future

        until = self.now + seconds
        def wait(delay):
            self.assertTrue(0 <= delay <= 5)
            self.now += delay
            if after_wait:
                after_wait()
            if self.now >= until:
                self.halt.set()
            return self.halt.is_set()

        self.halt.clear()
        with patch.object(service, "ThreadPoolExecutor", return_value=nullcontext(
                SimpleNamespace(submit=submit))) as pool, patch.object(self.halt, "wait", side_effect=wait):
            service.run(self.folder, self.plan, self.halt, grant=self.grant)
        if pool.called:
            pool.assert_called_once_with(max_workers=30)

    def test_both_sources_only_settled_reviews_spacing_and_late_receipt(self):
        self.upstream(0)
        self.upstream(119)
        self.upstream(120)
        self.upstream(239)
        self.upstream(1, stage="derive")
        self.upstream(2, active=True)
        self.upstream(122, breach=1)
        def preflight(i, stage, folder):
            if stage == "repair":
                raise BlockingIOError()
            return b"mock"
        self.grant._body.side_effect = preflight
        def late():
            if self.now == 105:
                self.upstream(123)
        self.drive(after_wait=late)
        self.assertEqual(self.sent, [(0,"formalize",100), (119,"formalize",101),
                                     (120,"formalize",102), (239,"formalize",103), (123,"formalize",105)])

    def test_repair_waits_for_protocol_checked_failure_once_only(self):
        for i in (5, 121):
            self.upstream(i)
            self.formal(i)
        path = self.folder/"compile"/("e"*64)
        def preflight(i, stage, folder):
            self.assertEqual(stage, "repair")
            if i == 121:
                raise ValueError("no failure")
            path.read_bytes()
            return b"verified failure"
        self.grant._body.side_effect = preflight
        def arrive():
            if self.now == 110:
                path.parent.mkdir()
                path.write_bytes(b"fixture")
        self.drive(20, arrive)
        self.assertEqual(self.sent, [(5, "repair", 110)])
        self.assertEqual(funding.read(self.path)["denied"], ["121-repair"])
        self.drive()
        self.grant.call.assert_called_once_with(5, "repair")

    def test_duplicate_suppression_after_interrupted_handoff_and_denial(self):
        for i in range(5):
            self.upstream(i)
        funding.save(self.path, dict(key=self.folder.name, issued=["0-formalize"],
                                     denied=["1-formalize"], stop=False))
        self.formal(2, active=True)
        def preflight(i, *args):
            if i == 3:
                raise ValueError("not eligible")
            return b"mock"
        self.grant._body.side_effect = preflight
        self.grant.call.side_effect = lambda *_: dict(state="blocked")
        self.drive(15)
        self.grant.call.assert_called_once_with(4, "formalize")
        self.assertEqual(self.grant._body.call_count, 2)
        self.assertCountEqual(funding.read(self.path)["denied"],
                              ["1-formalize", "3-formalize", "4-formalize"])

    def test_actual_protocol_rejects_success_and_wrong_vm_receipt(self):
        from tools import analysis_formal_grant as controller
        protocol = controller.protocol
        root = self.lab/"fake-cloud"
        plan = dict(run="fixture")
        vm = digest(encode(plan))
        (root/vm).mkdir(parents=True)
        funding.save(root/"pointer", vm)
        funding.save(root/vm/"plan.json", plan)
        funding.save(root/vm/"job.json", dict(key=vm, decision="approved", instance_id=7,
                                               started=1, expires=200))
        (self.folder/"compile").mkdir()
        for i in range(3):
            self.upstream(i)
            self.formal(i)
            key = digest(f"fixture {i}".encode())
            receipt = dict(ok=i==1, reason="accepted" if i==1 else "compile_error",
                           diagnostic="", builds=2, axioms=[], sha256=key, theorem="candidate")
            funding.save(self.folder/"compile"/key, dict(vm=vm, run="fixture", at=99,
                         instance=8 if i==2 else 7, grant=self.folder.name, receipt=receipt))
        self.grant._body = controller._body
        with patch.object(protocol.host.vm, "ROOT", root), patch.object(protocol.host, "POINTER", root/"pointer"), \
                patch.object(protocol, "candidate", return_value=("fixture", "claim", "draft")), \
                patch.object(protocol, "answer", side_effect=lambda folder, i, stage: f"fixture {i}"):
            self.drive()
        self.assertEqual(self.sent, [(0, "repair", 100)])
        self.assertEqual(funding.read(self.path)["denied"], ["1-repair", "2-repair"])

    def test_existing_thirty_leases_prevent_dispatch(self):
        for i in range(30):
            self.formal(i, active=True)
        self.upstream(100)
        self.drive()
        self.grant.call.assert_not_called()

    def test_existing_breach_stops_before_preflight(self):
        self.upstream(1)
        self.formal(0, held=True)
        self.drive()
        self.grant._body.assert_not_called()
        self.assertEqual(funding.read(self.path)["reason"], "ledger")

    def test_held_worker_stops_current_wave(self):
        self.upstream(0)
        self.upstream(120)
        self.grant.call.side_effect = lambda *_: dict(state="held")
        self.drive()
        self.grant.call.assert_called_once_with(0, "formalize")
        self.assertTrue(funding.read(self.path)["stop"])

    def test_no_handoff_from_cutoff_onward(self):
        self.plan["expires"] = self.now + 946
        self.upstream(0)
        self.upstream(1)
        self.drive()
        self.assertEqual(self.sent, [(0, "formalize", 100)])
        self.assertEqual(funding.read(self.path)["at"], 101)
