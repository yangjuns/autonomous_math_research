"""Offline resident retirement with real queue reads, ACK validation and local files."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zlib

from lab.store import digest, encode
from tools import knowledge_feed, lean_handoff as handoff, release_watch
from tools import lean_queue_deploy as queue, lean_queue_refill as refill, lean_queue_worker as worker


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat()


def frame(row):
    raw = encode(row)
    return "LEAN_QUEUE_V1 " + digest(raw) + " " + queue.old._b64(zlib.compress(raw))


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.now = 2000.0
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.folder = self.root / queue.old.LEASE
        self.dest = self.folder / "lean-queue"
        self.marker = self.folder / "cpu-stopped.json"
        self.lease = dict(project="test", name="resident")
        self.job = dict(instance_id="88", started=1000.0, expires=5000.0)
        self.machine = dict(id=88, status="STOPPING")
        self.stops = []
        self.stop_error = None
        self.enterContext(patch.object(handoff, "time", SimpleNamespace(time=lambda: self.now)))
        self.enterContext(patch.object(handoff.vm, "ROOT", self.root))
        self.enterContext(patch.object(handoff.vm, "_command", side_effect=AssertionError("offline only")))
        self.enterContext(patch.object(handoff.vm, "_instance", side_effect=self.instance))
        self.enterContext(patch.object(queue.old, "_lease", return_value=(self.folder, self.lease, self.job)))
        self.enterContext(patch.object(queue.old, "_guard"))
        self.serial = self.enterContext(patch.object(queue.old, "_serial", return_value=""))
        self.enterContext(patch.object(queue, "_health"))
        self.enterContext(patch.object(queue.sync, "POINTER", self.root/"verification30.json"))
        self.enterContext(patch.object(knowledge_feed, "OUTPUT", self.root/"knowledge.json"))
        self.enterContext(patch.object(release_watch, "OUTPUT", self.root/"release.json"))

        self.task = dict(source="a"*64, fragment="f"*64, target="Fixture.checked", axioms=[])
        groups = {self.task["source"]: [self.task]}
        self.enterContext(patch.object(refill, "_catalog", return_value=groups))
        self.enterContext(patch.object(refill.sources, "task_id", worker.task_id))
        self.record = dict(at=1900.0, instance="88", deployment="d"*64, seats=queue.SEATS,
                           worker=queue.WORKER, expires=5000.0, excluded=[], startup="e"*64)
        self.enterContext(patch.object(queue, "_installation", return_value=self.record))
        plan = dict(previous=None, incremental_nusd=0, start=1970.0, tasks=[self.task],
                    **{key: self.record[key] for key in queue.FIELDS})
        self.run_id = plan["run"] = digest(encode(plan))
        self.enterContext(patch.object(refill, "FIRST_RUN", self.run_id))
        self.order = encode(dict(run=self.run_id))
        self.verify_identity = queue._identity
        self.identity = self.enterContext(patch.object(queue, "_identity", return_value=self.order.decode()))
        self.head = self.dest/"jobs"/self.run_id
        self.head.mkdir(parents=True)
        self.receipt = self.head/"receipt.json"
        handoff.save(queue.sync.POINTER, queue.old.LEASE)
        handoff.save(self.dest/"boot.json", dict(requested=1910.0))
        handoff.save(self.head/"plan.json", plan)
        (self.head/"order.json").write_bytes(self.order)
        handoff.save(self.head/"sent.json", dict(run=self.run_id, at=1971.0, order=digest(self.order)))
        result = worker._receipt(self.task, "verified", "ok", worker._expected(self.task))
        ended = [dict(id=worker.task_id(self.task), start=1973.0, end=1975.0, result=result)]
        self.row = dict(deployment=self.record["deployment"], run=self.run_id, order=digest(self.order),
                        accepted=1972.0, at=1999.0, active=[], ended=ended)
        self.beat = dict(deployment=self.record["deployment"], head=self.run_id, at=1999.0, blocked=False)
        handoff.save(self.receipt, self.row)
        handoff.save(self.dest/"heartbeat.json", self.beat)
        self.local = {key:dict(checked=1990.0, success=1990.0, origin="local", status=304)
                      for key in knowledge_feed.watch.SOURCES}
        handoff.save(knowledge_feed.OUTPUT, dict(sources=self.local))
        self.release = dict(at=1990.0, last_ok=1990.0, failures=0, tag="test")
        handoff.save(release_watch.OUTPUT, self.release)

    def instance(self, lease, command, *args, **kwargs):
        self.assertEqual(lease, self.lease)
        if command == "describe":
            return json.dumps(self.machine)
        self.assertEqual(command, "stop")
        self.assertEqual(kwargs["timeout"], 240)
        switch = handoff._read(handoff.path())
        self.assertEqual(switch["state"], "stopping")
        self.assertEqual(switch["orders"], [])
        self.assertEqual(switch["resident"], handoff.sealed(self.folder, self.now)[0])
        self.stops.append(self.now)
        if self.stop_error:
            raise self.stop_error
        return ""

    def assert_refused(self):
        with self.assertRaises(ValueError):
            handoff.retire(stop=True)
        self.assertFalse(handoff.switched())
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.stops)

    def test_read_only_drain_and_completed_catalog(self):
        self.assertEqual(handoff.retire(), dict(state="drained", completed=1))
        seal, record, remaining = handoff.sealed(self.folder, self.now)
        self.assertEqual(seal["head"], self.run_id)
        self.assertEqual(seal["instance"], self.job["instance_id"])
        self.assertEqual(record, self.record)
        self.assertEqual(remaining, {self.task["source"]: []})
        self.assertFalse(handoff.switched())
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.stops, [])

    def test_stop_then_confirm_retirement_exactly_once(self):
        result = handoff.retire(stop=True)
        self.assertEqual(result, dict(state="stopping", provider="STOPPING", completed=1))
        self.assertTrue(handoff.switched())
        self.assertEqual(handoff.retire(stop=True), result)
        self.assertFalse(self.marker.exists())
        self.now += 12
        self.machine.update(status="TERMINATED", lastStopTimestamp=stamp(2010))
        self.assertEqual(handoff.retire()["state"], "stopping")
        self.assertFalse(self.marker.exists())
        retired = handoff.retire(stop=True)
        self.assertEqual(retired, dict(state="retired", provider="TERMINATED", completed=1))
        self.assertEqual(handoff.retire(stop=True), retired)
        self.assertEqual(handoff._read(self.marker), dict(instance="88", at=2010.0))
        self.assertEqual(handoff._read(handoff.path())["stopped"], 2010.0)
        self.assertEqual(self.stops, [2000.0])

    def test_ambiguous_stop_is_reconciled_without_reissuing_it(self):
        self.stop_error = subprocess.TimeoutExpired("stop", 240)
        with self.assertRaises(subprocess.TimeoutExpired):
            handoff.retire(stop=True)
        self.assertEqual(handoff._read(handoff.path())["state"], "stopping")
        self.now += 250
        self.machine.update(status="TERMINATED", lastStopTimestamp=stamp(2050))
        self.assertEqual(handoff.retire(stop=True)["state"], "retired")
        self.assertEqual(self.stops, [2000.0])

    def test_incomplete_nonlocal_or_stale_source_blocks_stop(self):
        name = next(iter(self.local))
        for update in (None, dict(origin="cloud"), dict(checked=1100, success=1100),
                       dict(checked=2001, success=2001), dict(success=1989), dict(status=503)):
            with self.subTest(update=update):
                sources = self.local.copy()
                if update is None:
                    del sources[name]
                else:
                    sources[name] = dict(sources[name], **update)
                handoff.save(knowledge_feed.OUTPUT, dict(sources=sources))
                self.assert_refused()

    def test_failed_or_expired_release_blocks_stop_even_with_recent_success(self):
        for update in (dict(at=1600, last_ok=1600), dict(at=1720, last_ok=1720),
                       dict(at=1999, failures=1), dict(tag="")):
            with self.subTest(update=update):
                handoff.save(release_watch.OUTPUT, dict(self.release, **update))
                self.assert_refused()

    def test_stale_or_incomplete_or_unsuccessful_receipt_blocks_stop(self):
        failure = worker._receipt(self.task, "timeout", "timeout")
        for update in (dict(at=1964.0), dict(ended=[]), dict(order="b"*64),
                       dict(ended=[dict(self.row["ended"][0], result=failure)])):
            with self.subTest(field=next(iter(update))):
                handoff.save(self.receipt, dict(self.row, **update))
                self.assert_refused()
        self.receipt.unlink()
        self.assert_refused()

    def test_missing_sent_record_or_unacknowledged_order_blocks_stop(self):
        (self.head/"sent.json").unlink()
        self.assert_refused()
        handoff.save(self.head/"sent.json", dict(run=self.run_id, at=1971.0, order=digest(self.order)))
        (self.dest/"jobs"/("b"*64)).mkdir()
        self.assert_refused()

    def test_stale_or_blocked_heartbeat_and_changed_metadata_block_stop(self):
        for update in (dict(blocked=True), dict(at=1964.0), dict(head=None)):
            handoff.save(self.dest/"heartbeat.json", dict(self.beat, **update))
            self.assert_refused()
        handoff.save(self.dest/"heartbeat.json", self.beat)
        self.identity.side_effect = [self.order.decode(), "different"]
        self.assert_refused()

    def test_changed_but_still_well_formed_terminal_receipt_invalidates_seal(self):
        handoff.retire(stop=True)
        self.machine.update(status="TERMINATED", lastStopTimestamp=stamp(self.now))
        handoff.save(self.receipt, dict(self.row, ended=[dict(self.row["ended"][0], end=1976.0)]))
        with self.assertRaises(ValueError):
            handoff.retire(stop=True)
        self.assertEqual(handoff._read(handoff.path())["state"], "stopping")
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.stops, [2000.0])

    def test_reused_instance_name_is_detected_before_any_stop(self):
        self.machine.update(id=99, status="RUNNING", metadata={"items": []})
        self.identity.side_effect = self.verify_identity
        with patch.object(queue, "_old", return_value=({}, {}, "")):
            self.assert_refused()
        self.serial.assert_not_called()

    def test_invalid_provider_identity_or_stop_time_never_seals_retirement(self):
        handoff.retire(stop=True)
        for ident, when in ((99, stamp(2000)), (88, stamp(1999)), (88, stamp(2006)),
                            (88, "1970-01-01T00:33:20")):
            with self.subTest(instance=ident, when=when):
                self.machine.update(id=ident, status="TERMINATED", lastStopTimestamp=when)
                with self.assertRaises(ValueError):
                    handoff.retire(stop=True)
                self.assertFalse(self.marker.exists())
                self.assertEqual(handoff._read(handoff.path())["state"], "stopping")
        self.assertEqual(self.stops, [2000.0])

    def test_running_retry_needs_fresh_repeated_frames_after_240_seconds(self):
        self.machine["status"] = "RUNNING"
        handoff.retire(stop=True)
        original = handoff._read(handoff.path())["resident"]
        self.now += 240
        handoff.retire(stop=True)
        self.assertEqual(self.stops, [2000.0])
        self.now += 1
        with self.assertRaises(ValueError):
            handoff.retire(stop=True)
        self.assertEqual(self.stops, [2000.0])
        self.serial.return_value = "\n".join(frame(dict(row, at=self.now)) for row in (self.row, self.beat))
        self.assertEqual(handoff.retire(stop=True)["state"], "stopping")
        self.assertEqual(handoff._read(self.receipt)["at"], self.now)
        self.assertEqual(handoff._read(handoff.path())["resident"], original)
        self.assertEqual(handoff._read(handoff.path())["requested"], self.now)
        handoff.retire(stop=True)
        self.assertEqual(self.stops, [2000.0, 2241.0])

    def test_running_retry_rechecks_both_local_collectors_before_another_stop(self):
        self.machine["status"] = "RUNNING"
        handoff.retire(stop=True)
        self.now += 901
        self.serial.return_value = "\n".join(frame(dict(row, at=self.now)) for row in (self.row, self.beat))
        fresh_sources = {name:dict(row, checked=self.now, success=self.now) for name, row in self.local.items()}
        fresh_release = dict(self.release, at=self.now, last_ok=self.now)
        for sources, release in ((self.local, fresh_release), (fresh_sources, self.release)):
            handoff.save(knowledge_feed.OUTPUT, dict(sources=sources))
            handoff.save(release_watch.OUTPUT, release)
            with self.assertRaises(ValueError):
                handoff.retire(stop=True)
            self.assertEqual(handoff._read(handoff.path())["requested"], 2000.0)
            self.assertEqual(self.stops, [2000.0])
        handoff.save(release_watch.OUTPUT, fresh_release)
        self.assertEqual(handoff.retire(stop=True)["state"], "stopping")
        self.assertEqual(self.stops, [2000.0, 2901.0])

    def test_stopping_recovery_rejects_changed_observations_or_another_order(self):
        self.machine["status"] = "RUNNING"
        handoff.retire(stop=True)
        self.now += 241
        changed = dict(self.row, at=self.now, ended=[dict(self.row["ended"][0], end=1978.0)])
        self.serial.return_value = frame(changed) + "\n" + frame(dict(self.beat, at=self.now))
        with self.assertRaises(ValueError):
            handoff.retire(stop=True)
        self.assertEqual(handoff._read(self.receipt), self.row)
        switch = handoff._read(handoff.path())
        handoff.save(handoff.path(), dict(switch, orders=["f"*64]))
        self.serial.return_value = frame(dict(self.row, at=self.now))
        with self.assertRaises(ValueError):
            handoff.retire(stop=True)
        self.assertEqual(self.stops, [2000.0])
