"""The Lean pool's two model calls are distinct from each other and from cloud work."""
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import funding
import tools
from lab import shift
from lab.store import digest, encode
from tools import institute_review as review, lean_pool_billing as billing, pool_billing


class LeanPoolPatrol(TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch.object(billing, "activate", side_effect=AssertionError))
        root = self.lab / "lean-pool"
        root.mkdir()
        self.queue = self.enterContext(closing(sqlite3.connect(root / "lab.db")))
        self.queue.execute("CREATE TABLE lean_jobs(uid, grant_key, state, stage)")
        self.source = dict(state="running", updated=1999, reason="private", limit=2, active=2,
                           queue=dict(formalize=1, audit=3, cloud=7), totals=dict(verified=1, held=0, failed=0))
        self.enterContext(patch.object(tools, "lean_pool", SimpleNamespace(snapshot=lambda: self.source), create=True))

    def job(self, stage, *, trace=True, legacy=False):
        uid = digest(encode(stage))
        plan = dict(uid=uid, cap=billing.CAP, expires=5000, max_calls=2, provider=asdict(billing.RATE))
        key = digest(encode(plan))
        folder = self.lab / "funding" / key
        (folder / "trial").mkdir(parents=True)
        (folder / billing.LOCK).touch()
        funding.save(folder / "plan.json", plan)
        funding.save(folder / "decision.json", billing._decision(plan, key, 1100))
        marker = billing._pointer(uid)
        marker.parent.mkdir(exist_ok=True)
        funding.save(marker, key)
        self.queue.execute("INSERT INTO lean_jobs VALUES(?,?,?,?)", (uid, key, "busy", stage))
        self.queue.commit()
        op = (pool_billing if legacy else billing)._operation(key, stage)
        with closing(sqlite3.connect(folder / "trial/lab.db")) as db, db:
            db.executescript("""
                CREATE TABLE model_calls(id, inputs, cost, result, settled, breach, bound);
                CREATE TABLE history(attempt, inputs, outcome, actor, at);
                CREATE TABLE cohort_leases(operation, expiry);
            """)
            db.execute("INSERT INTO model_calls VALUES(?,1,NULL,NULL,NULL,0,?)", (op, billing.RATE.bound))
            db.execute("INSERT INTO history VALUES(?,1,'started',?,1900)", (op, billing.RATE.model))
            db.execute("INSERT INTO cohort_leases VALUES(?,?)", (op, 2050))
        if trace:
            (folder / "timing").mkdir()
            funding.save(folder / "timing" / op, dict(at=1901, ms=250, sent_ms=100, state="sent"))
        return folder

    def record(self, lean):
        batch = dict(state="done", independent=True, total=1, drafts=1, reviews=1,
                     failed=0, held=0, active=0, peak=1, first_sent=1400, at=1500)
        pools = dict(state="running", api=4, totals=dict(held=0), queue=dict(screen=0, ready=2, review=1))
        snapshot = dict(at=2000, vm_live=False, retired=True, research=0, qc=0, inbox=0, intake={},
                        timeouts=0, integrity=dict(total=0, verified=0, original=0, astra_control=True),
                        flow=dict(paired=0, returned=0, available=0, missing=0), api=123,
                        lean_pool=lean, research_pools=pools, separation=batch)
        return review.update({}, snapshot, "test")

    def test_lean_two_stages_are_counted_once_cloud_never_counted(self):
        self.job("formalize")
        self.job("audit")
        self.queue.execute("INSERT INTO lean_jobs VALUES('vm',NULL,'busy','cloud')")
        self.queue.commit()
        lean = review._pool_sample(2000, lean=True)
        self.assertEqual(lean["api_by_role"], dict(formalize=1, audit=1))
        record = self.record(lean)
        for sample in (record["latest"], record["patrol"], record["history"][-1]):
            self.assertEqual((sample["legacy_api"], sample["research_pools"]["api"], sample["api"]), (0, 4, 6))
            self.assertEqual(sample["lean_pool"]["queue"]["cloud"], 7)
            self.assertEqual((sample["research"], sample["qc"]), (0, 0))
        self.assertIn("Lean 池模型请求 2 路", record["proposal"]["finding"])
        self.assertNotIn("private", str(record))
        self.assertIn("不能直接计入证明进度", str(record["priorities"]))

    def test_reservation_and_terminal_are_not_live(self):
        self.job("formalize", trace=False)
        folder = self.job("audit")
        with closing(sqlite3.connect(folder / "trial/lab.db")) as db, db:
            db.execute("UPDATE model_calls SET cost=8, settled=1920")
        lean = review._pool_sample(2000, lean=True)
        self.assertEqual((lean["active"], lean["api"], lean["unconfirmed"]), (2, 0, 1))
        self.assertEqual(self.record(lean)["patrol"]["api"], 4)

    def test_wrong_operation_or_stale_telemetry_preserves_separate_counts(self):
        self.job("audit", legacy=True)
        lean = review._pool_sample(2000, lean=True)
        self.assertIsNone(lean["api"])
        self.assertEqual(lean["queue"]["audit"], 3)
        self.assertIsNone(self.record(lean)["patrol"]["api"])
        self.assertEqual(review._pool_sample(2100, lean=True)["state"], "stale")
        self.source["active"] = True
        self.assertEqual(review._pool_sample(2000, lean=True), dict(state="unknown", api=None))

    def test_duplicate_billing_key_is_not_counted_twice(self):
        self.job("audit")
        self.queue.execute("INSERT INTO lean_jobs SELECT * FROM lean_jobs")
        self.queue.commit()
        self.assertIsNone(review._pool_sample(2000, lean=True)["api"])

    def test_refresh_uses_separate_lean_sample_without_creating_a_worker(self):
        self.job("formalize")
        old = dict(at=2000, vm_live=False, retired=True, research=0, qc=0, inbox=0, intake={},
                   timeouts=0, integrity=dict(total=0, verified=0, original=0, astra_control=True),
                   flow=dict(paired=0, returned=0, available=0, missing=0), api=2)
        with (patch.object(review, "historical_snapshot", return_value=("test", old)),
              patch("tools.workflow.snapshot", return_value=dict(experiments=None, growth=None, cloud=None)),
              patch("tools.hypothesis_cycle.patrol", return_value=None),
              patch.object(review.time, "time", return_value=2000),
              patch.object(funding, "save", side_effect=AssertionError)):
            record = review.refresh(self.lab, {}, 2000)
        self.assertEqual(record["patrol"]["api"], 3)
        self.assertEqual(record["latest"]["lean_pool"]["api"], 1)
        self.assertNotIn("research_pools", record["latest"])
        self.assertEqual(record["patrol"]["research"], 0)
