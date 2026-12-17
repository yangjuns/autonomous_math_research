"""Offline checks of pinned Lean inputs and local ACK handling. No signing or Lean execution."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lab import mission
from lab.store import digest, encode
from tools import lean_queue_deploy as queue, lean_queue_refill as refill
from tools import lean_queue_sources as sources, lean_queue_worker as worker


# Historical revisions and their independent manifest pins, before the fifth source.
HISTORY = {
    "70716a7e6295f539dca85176122d91367c9a3f86d377a1c3f01b04b7d50659c4":
        (9, "3698e33fe6fd5f3cf557cb419561959a4e5a2e3c5f0c501906e72f15de81f101"),
    "8b009bb982f54efc8dcfe984fe066f1a6f538deffc02b2b5cd4d4a35ef73f911":
        (2, "6c92dca0360a9ba7da2b516223d359b0b07e3d9876da1a9d518c07881d3e5219"),
    "b80c5555b4f6b0757fda9a55760732e6bd68f8f5c34b83d0051f07d6d0c10115":
        (12, "99e84e6adc176d63610a826909a49027dc41fb0cde1f7d9704414d9b74fdf4b9"),
    "639ef082b4cf79b0bf19e829be0d9c5067680c5e40c1d6b03697d8ce26d3370a":
        (9, "093813dc82c61f0f90e92fe6b82497410dd2b6e5dad1ad86efae1729eddf2854"),
}
HISTORICAL_PINS = {key: pin for key, (_, pin) in HISTORY.items()}
FINITE_PATH = Path(__file__).resolve().parents[1] / "proofs/FregeFinite.lean"


def task_id(task):
    raw = json.dumps(task, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(raw.encode()).hexdigest()


class CatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = sources.catalog()

    def test_historical_manifests(self):
        for revision, (count, pin) in HISTORY.items():
            with self.subTest(revision=revision):
                tasks = [t for t in self.tasks if t["source"] == revision]
                self.assertEqual(len(tasks), count)
                ids = sorted(map(task_id, tasks))
                self.assertEqual(len(set(ids)), count)
                manifest = dict(metadata=sources.metadata(revision), tasks=ids)
                raw = json.dumps(manifest, ensure_ascii=False, sort_keys=True).encode()
                self.assertEqual(sha256(raw).hexdigest(), pin)
                self.assertEqual(refill.APPROVED[revision], pin)
                self.assertEqual(len(queue._approved(tasks)), count)

    def test_candidate_is_distinct_and_matches_signed_input_format(self):
        self.assertTrue(hasattr(sources, "FINITE"), "lean_queue_sources lacks the FINITE source pin")
        self.assertEqual(sha256(FINITE_PATH.read_bytes()).hexdigest(), sources.FINITE)
        self.assertEqual(sources._FILES[sources.FINITE], FINITE_PATH)
        self.assertNotIn(sources.FINITE, HISTORY)
        fresh = [t for t in self.tasks if t["source"] == sources.FINITE]
        self.assertGreater(len(fresh), 0)
        self.assertEqual(len(fresh), 17)
        self.assertEqual(len(self.tasks), 32 + len(fresh) + 5)
        self.assertIn("FregeFinite.sharedSample", [t["target"] for t in fresh])
        self.assertTrue(all(t["target"].startswith("FregeFinite.") for t in fresh))
        self.assertEqual(len(queue._approved(fresh)), len(fresh))
        self.assertLessEqual(len(fresh), queue.SEATS)
        seen = set()
        for task in self.tasks:
            self.assertEqual(task_id(task), sources.task_id(task))
            self.assertEqual(task_id(task), worker.task_id(task))
            keys = queue._signatures(task)
            self.assertEqual(keys, {task_id(task), (task["source"], task["target"]),
                                    (task["fragment"], task["target"])})
            self.assertTrue(seen.isdisjoint(keys))
            seen.update(keys)
        item = sources.metadata(sources.FINITE)
        if sources.FINITE in refill.APPROVED:
            manifest = dict(metadata=item, tasks=sorted(map(task_id, fresh)))
            self.assertEqual(digest(encode(manifest)), refill.APPROVED[sources.FINITE])
        scoped = dict(item, proof_scope=dict(item["proof_scope"], reviewed_at=100))
        self.assertTrue(mission.related(scoped, {"reviews": [{"at": 100}]}))
        # With the original approval set even a valid candidate is not eligible.
        with patch.object(refill, "APPROVED", HISTORICAL_PINS):
            groups = refill._catalog([])
        self.assertNotIn(sources.FINITE, groups)
        self.assertEqual(sum(map(len, groups.values())), 32)

    def test_disjoint_transfer_manifest_and_scope(self):
        tasks = [task for task in self.tasks if task["source"] == sources.DISJOINT]
        names = {"oneValid", "transfer", "missing", "sufficient", "overlap"}
        self.assertEqual({task["target"] for task in tasks},
                         {"DisjointTransfer." + name for name in names})
        manifest = dict(metadata=sources.metadata(sources.DISJOINT),
                        tasks=sorted(map(task_id, tasks)))
        pin = "b829fc3976395092069d7fd885b99485b37c286ac6f9fb78010fa365071be026"
        self.assertEqual(digest(encode(manifest)), pin)
        if sources.DISJOINT in refill.APPROVED:
            self.assertEqual(refill.APPROVED[sources.DISJOINT], pin)
        self.assertEqual(len(queue._approved(tasks)), 5)
        for task in tasks:
            body = sources.source(task)
            self.assertNotIn(b"import ", body)
            if task["target"] == "DisjointTransfer.sufficient":
                self.assertIn(b"def Gap ", body)
                self.assertIn(b"theorem transfer ", body)
                self.assertNotIn(b"theorem overlap ", body)
            if task["target"] == "DisjointTransfer.overlap":
                self.assertEqual(task["axioms"], [])
                self.assertNotIn(b"def Gap ", body)

    def test_reject_tampered_fragment_target_axioms_and_source(self):
        matches = [t for t in self.tasks if t["target"] == "FregeFinite.sharedSample"]
        self.assertEqual(len(matches), 1, "expected exactly one FregeFinite.sharedSample closure")
        task = matches[0]
        raw = sources.source(task)
        self.assertTrue(worker.validate_source(task, raw))
        self.assertFalse(worker.validate_source(task, raw + b"\n"))
        for changed in (dict(task, fragment=digest(raw + b"\n")), dict(task, source=sources.MASKS),
                        dict(task, target="FregeFinite.other"),
                        dict(task, axioms=[] if task["axioms"] else ["propext"])):
            with self.subTest(field=changed), self.assertRaises(ValueError):
                sources.source(changed)
        with TemporaryDirectory() as tmp:
            copy = Path(tmp) / "Main.lean"
            copy.write_bytes(sources._FILES[sources.FINITE].read_bytes() + b"\n")
            with patch.dict(sources._FILES, {sources.FINITE: copy}), self.assertRaises(ValueError):
                sources.source(task)

    def test_duplicate_excluded_and_missing_inputs_fail_closed(self):
        old = [t for t in self.tasks if t["source"] in HISTORY]
        with patch.object(refill, "APPROVED", HISTORICAL_PINS):
            for tasks, excluded in ((old + old[:1], []), (old, [old[0]["fragment"]]), (old[1:], [])):
                with patch.object(sources, "catalog", return_value=tasks), self.assertRaises(ValueError):
                    refill._catalog(excluded)


class QueueTest(unittest.TestCase):
    """Use temporary order and receipt files with no access to a VM or production ledger."""
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.folder = self.root / queue.old.LEASE
        self.dest = self.folder / "lean-queue"
        (self.dest / "jobs").mkdir(parents=True)
        (self.root / "verification30.json").write_bytes(encode(queue.old.LEASE))
        self.record = self.installation_fixture()
        self.enterContext(patch.object(queue.vm, "ROOT", self.root))
        self.enterContext(patch.object(queue.old, "_lease", return_value=(self.folder, {}, {})))
        for module, name in ((queue.vm, "_instance"), (queue.old, "_sign"), (queue, "dispatch"),
                             (queue.old, "_guard")):
            self.enterContext(patch.object(module, name, side_effect=AssertionError("offline only")))
        self.enterContext(patch.object(refill, "APPROVED", HISTORICAL_PINS))
        self.groups = refill._catalog([])
        self.first = self.groups[sources.MASKS] + self.groups[sources.SPARSE]
        self.head = None
        self.start = 110
        self.initial = self.order(self.first)
        self.enterContext(patch.object(refill, "FIRST_RUN", self.head))

    def installation_fixture(self):
        job = encode(dict(instance_id="fixture", expires=1000))
        (self.folder / "job.json").write_bytes(job)
        self.enterContext(patch.object(queue.old, "JOB", digest(job)))
        previous = self.folder / "clock-agent"
        previous.mkdir()
        (previous / "installation.json").write_bytes(encode(dict(deployment="a" * 64, authority="b" * 64)))
        (previous / "receipt.json").write_bytes(encode({}))
        (self.dest / "worker.py").write_bytes(Path(worker.__file__).read_bytes())
        (self.dest / "startup.sh").write_bytes(b"fixture")
        record = dict(at=99, lease=queue.old.LEASE, instance="fixture", seats=30, expires=1000,
                      previous="a" * 64, authority="b" * 64, worker=queue.WORKER, excluded=[],
                      incremental_nusd=0, terminal=digest(encode({})))
        record.update(deployment=digest(encode(record)), startup=digest(b"fixture"))
        (self.dest / "installation.json").write_bytes(encode(record))
        (self.dest / "boot.json").write_bytes(encode(dict(requested=100, deployment=record["deployment"])))
        return record

    def order(self, tasks, ack=True):
        start = self.start
        self.start += 10
        plan = dict(start=start, previous=self.head, tasks=tasks, incremental_nusd=0,
                    **{key: self.record[key] for key in queue.FIELDS})
        run = digest(encode(plan))
        plan["run"] = run
        path = self.dest / "jobs" / run
        path.mkdir()
        (path / "plan.json").write_bytes(encode(plan))
        order = encode(dict(run=run))
        (path / "order.json").write_bytes(order)
        (path / "sent.json").write_bytes(encode(dict(run=run, at=start, order=digest(order))))
        if ack:
            ended = []
            for task in tasks:
                result = worker._receipt(task, "verified", "ok", worker._expected(task))
                ended.append(dict(id=task_id(task), start=start + 2, end=start + 3, result=result))
            receipt = dict(run=run, deployment=self.record["deployment"], accepted=start + 1,
                           at=start + 4, order=digest(order), active=[], ended=ended)
            (path / "receipt.json").write_bytes(encode(receipt))
            self.head = run
        heartbeat = dict(deployment=self.record["deployment"], at=150, blocked=False, head=self.head)
        (self.dest / "heartbeat.json").write_bytes(encode(heartbeat))
        return path

    def decision(self, now):
        with patch.object(refill.time, "time", return_value=now):
            return refill.backlog()

    def test_previous_tasks_are_never_eligible_again(self):
        self.order(self.groups[sources.UNIFORM])
        self.order(self.groups[sources.NEGATIVE])
        status = queue.read(self.root, 151)
        self.assertEqual((status["state"], status["completed"], status["failed"]), ("done", 32, 0))
        report = self.decision(151)
        self.assertEqual((report["remaining"], report["reason"]), (0, "no_new_tasks"))
        self.order(self.first[:1])
        self.assertEqual(self.decision(151)["reason"], "invalid_evidence")

    def test_cannot_select_used_or_unapproved_revision_when_others_remain(self):
        heartbeat = json.loads((self.dest / "heartbeat.json").read_bytes())
        current = (self.initial / "order.json").read_text()
        status = queue.read(self.root, 151)
        self.assertTrue(status["fresh"])
        self.assertEqual(status["state"], "done")
        for revision in (sources.MASKS, digest(FINITE_PATH.read_bytes())):
            with self.subTest(revision=revision), self.assertRaisesRegex(ValueError, "no unused authorized"):
                queue._new_order(self.dest, self.record, [revision], 151, heartbeat, current, status)

    def test_deployed_worker_digest_is_immutable(self):
        self.assertEqual(queue.read(self.root, 151)["completed"], 11)
        path = self.dest / "worker.py"
        path.write_bytes(path.read_bytes() + b"\n")
        self.assertEqual(self.decision(151)["reason"], "unavailable")

    def test_pending_ack_keeps_prior_counts_and_blocks_refill(self):
        self.order(self.groups[sources.UNIFORM], ack=False)
        status = queue.read(self.root, 151)
        self.assertEqual((status["state"], status["total"], status["completed"]), ("awaiting", 11, 11))
        self.assertIsNone(status["active"])
        self.assertIsNone(status["queued"])
        self.assertEqual(self.decision(151)["reason"], "awaiting")
        with self.assertRaises(ValueError):
            refill._remaining(self.dest, self.record, self.groups, status, 151)

    def test_stale_heartbeat_retains_sealed_outcomes_only(self):
        self.assertTrue(queue.read(self.root, 185)["fresh"])
        status = queue.read(self.root, 186)
        self.assertFalse(status["fresh"])
        self.assertEqual((status["state"], status["completed"], status["active"]), ("done", 11, None))
        self.assertEqual(self.decision(186)["reason"], "stale")

    def test_fresh_heartbeat_cannot_refresh_old_running_task(self):
        path = self.initial / "receipt.json"
        data = json.loads(path.read_bytes())
        row = data["ended"].pop()
        data.update(active=[dict(id=row["id"], start=row["start"])], at=116)
        path.write_bytes(encode(data))
        live = queue.read(self.root, 151)
        self.assertEqual((live["state"], live["active"]), ("active", 1))
        stale = queue.read(self.root, 152)
        self.assertTrue(stale["fresh"])
        self.assertEqual((stale["state"], stale["active"], stale["completed"]), ("stale", None, 10))
        self.assertEqual(self.decision(152)["reason"], "stale")

    def test_ack_cannot_predate_the_local_send_record(self):
        path = self.initial / "sent.json"
        sent = json.loads(path.read_bytes())
        sent["at"] = 112
        path.write_bytes(encode(sent))
        self.assertEqual(self.decision(151)["reason"], "invalid_evidence")

    def test_invalid_terminal_result_and_order_are_rejected(self):
        path = self.initial / "receipt.json"
        data = json.loads(path.read_bytes())
        row = data["ended"][0]
        row["result"]["diagnostic"]["digest"] = "0" * 64
        path.write_bytes(encode(data))
        self.assertEqual(self.decision(151)["reason"], "unavailable")
        row["result"] = None
        path.write_bytes(encode(data))
        self.assertEqual(self.decision(151)["reason"], "failed")
        (self.initial / "order.json").write_bytes(b"{}")
        self.assertEqual(self.decision(151)["reason"], "unavailable")
