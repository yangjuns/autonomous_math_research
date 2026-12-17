"""Only verified sends count as API traffic in the independent pools."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import funding
from lab import shift
from lab.store import digest, encode
from tools import institute_review as review, pool_billing as billing, research_dispatch


class PoolPatrol(TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.enterContext(patch.object(billing, "activate", side_effect=AssertionError))
        self.pools = self.lab / "research-pools"
        self.pools.mkdir()
        self.queue = self.enterContext(closing(sqlite3.connect(self.pools / "lab.db")))
        self.queue.execute("CREATE TABLE pool_jobs(uid, grant_key, state, stage, step)")
        self.source = dict(state="running", updated=1999, reason="private", low=20, high=50,
                           pools={r: dict(limit=n, active=2) for r,n in
                                  (("thinker", 3), ("screener", 3), ("researcher", 10), ("reviewer", 3))},
                           queue=dict(ready=1, screen=0, review=3, thinking=2, research=0),
                           totals=dict(accepted=1, held=0, failed=0, rejected=1),
                           recent=[{"id": "private-id"}])
        self.live_snapshot = research_dispatch.snapshot
        self.enterContext(patch.object(research_dispatch, "snapshot", return_value=self.source))
        self.legacy = dict(at=2000, vm_live=False, retired=True, research=0, qc=0, inbox=0, intake={},
                           timeouts=0, integrity=dict(total=0, verified=0, original=0, astra_control=True),
                           flow=dict(paired=0, returned=0, available=0, missing=0), api=123,
                           separation=dict(state="active", independent=True, total=10, drafts=6, reviews=3,
                                           failed=1, inadmissible=1, active=3, held=1, peak=9,
                                           first_sent=1811.5, at=1998.25))

    def add_job(self, uid, stage, *, sent=True, terminal=False, expiry=2050):
        plan = dict(uid=uid, depth=4, cap=billing._limit(4), expires=5000)
        key = digest(encode(plan))
        folder = self.lab / "funding" / key
        (folder / "trial").mkdir(parents=True)
        funding.save(folder / "plan.json", plan)
        funding.save(folder / "decision.json", billing._decision(plan, key, 1100))
        marker = billing._pointer(uid)
        marker.parent.mkdir(exist_ok=True)
        funding.save(marker, key)
        step = int(stage[-1]) if stage.startswith("research") else 1
        self.queue.execute("INSERT INTO pool_jobs VALUES(?,?,?,?,?)", (uid, key, "busy", stage[:8], step))
        self.queue.commit()
        op = billing._operation(key, stage)
        with closing(sqlite3.connect(folder / "trial/lab.db")) as db, db:
            db.executescript("""
                CREATE TABLE model_calls(id, inputs, cost, result, settled, breach, bound);
                CREATE TABLE history(attempt, inputs, outcome, actor, at);
                CREATE TABLE cohort_leases(operation, expiry);
            """)
            db.execute("INSERT INTO model_calls VALUES(?,1,NULL,NULL,NULL,0,?)", (op, billing.RATE.bound))
            db.execute("INSERT INTO history VALUES(?,1,'started',?,1900)", (op, billing.RATE.model))
            db.execute("INSERT INTO cohort_leases VALUES(?,?)", (op, expiry))
        if sent:
            (folder / "timing").mkdir()
            state = "response.completed" if terminal else "sent"
            funding.save(folder / "timing" / op, dict(at=1901, ms=250, sent_ms=100, state=state))
        return folder

    def test_count_actual_sends_separately_from_workers_and_legacy(self):
        for stage in ("thinker", "research2", "screen", "review"):
            self.add_job(stage, stage)
        self.add_job("connecting", "thinker", sent=False)
        self.add_job("completed", "research4", terminal=True)
        self.add_job("expired", "review", expiry=1999)
        pools = review._pool_sample(2000)
        self.assertEqual(pools["api_by_role"], dict(thinker=1, screener=1, researcher=1, reviewer=1))
        self.assertEqual(pools["pools"], self.source["pools"])
        self.assertEqual(pools["api"], 4)
        record = review.update({}, dict(self.legacy, research_pools=pools), "test")
        for sample in (record["latest"], record["history"][-1], record["patrol"]):
            self.assertEqual((sample["api"], sample["legacy_api"], sample["research"]), (7, 3, 0))
            self.assertEqual(sample["separation"]["active"], 3)
            self.assertEqual(sample["research_pools"]["totals"]["accepted"], 1)
        self.assertIn("独立验收", str(record["priorities"]))
        self.assertNotIn("private", str(record))

    def test_unknown_grant_keeps_inventory_not_total(self):
        folder = self.add_job("lost", "thinker")
        (folder / "decision.json").unlink()
        pools = review._pool_sample(2000)
        self.assertEqual(pools["queue"]["ready"], 1)
        self.assertIsNone(pools["api"])
        record = review.update({}, dict(self.legacy, research_pools=pools), "test")
        self.assertIsNone(record["patrol"]["api"])
        self.assertEqual(record["patrol"]["legacy_api"], 3)

    def test_stale_or_spoofed_counts_never_imply_live_calls(self):
        self.assertIsNone(review._pool_sample(2100)["api"])
        for role in ("screener", "reviewer"):
            with self.subTest(role=role), patch.dict(self.source["pools"][role], active=True):
                self.assertEqual(review._pool_sample(2000), dict(state="unknown", api=None))

    def test_legacy_worker_snapshot_never_invents_screening_capacity(self):
        self.source["pools"].pop("screener")
        self.add_job("screen-only", "screen")
        sample = review._pool_sample(2000)
        self.assertNotIn("screener", sample["pools"])
        self.assertEqual(sample["api_by_role"]["screener"], 1)
        self.assertEqual(sample["api_by_role"]["reviewer"], 0)
        self.assertEqual(sample["api"], 1)

    def test_dispatch_snapshot_splits_screening_and_final_review(self):
        self.add_job("screen", "screen")
        self.add_job("review", "review")
        self.queue.executescript("""
            ALTER TABLE pool_jobs ADD COLUMN changed REAL DEFAULT 1999;
            CREATE TABLE pool_control(updated, state, reason);
            INSERT INTO pool_control VALUES(1999, 'running', 'private');
        """)
        with (patch.object(research_dispatch, "snapshot", self.live_snapshot),
              patch.object(review.time, "time", return_value=2000)):
            sample = review._pool_sample(2000)
        self.assertEqual(sample["pools"]["screener"], dict(active=1, limit=3))
        self.assertEqual(sample["pools"]["reviewer"], dict(active=1, limit=3))
        self.assertEqual(sample["api_by_role"], dict(thinker=0, screener=1, researcher=0, reviewer=1))
        self.assertEqual(sample["api"], 2)

    def test_completed_old_order_does_not_trigger_a_new_batch_escalation(self):
        batch = dict(self.legacy["separation"], state="done", at=1850, drafts=10, reviews=10,
                     active=0, failed=0, inadmissible=0, held=0)
        self.add_job("screen", "screen")
        pools = review._pool_sample(2000)
        record = review.update({}, dict(self.legacy, separation=batch, research_pools=pools), "test")
        self.assertIn("待研究 1 题", record["proposal"]["finding"])
        self.assertIn("题面筛选 1 路，研究结果复审 0 路", record["proposal"]["finding"])
        self.assertNotIn("三池", str(record["priorities"]))
        self.assertNotIn("transition", record["patrol"])

    def test_wrong_stage_is_not_counted_as_a_live_request(self):
        self.add_job("bad", "thinker")
        self.queue.execute("UPDATE pool_jobs SET stage='review'")
        self.queue.commit()
        self.assertIsNone(review._pool_sample(2000)["api"])
