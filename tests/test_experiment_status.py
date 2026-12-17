"""Synthetic, temporary verification leases only. No cloud, service, or model access."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cloud_trial
from tools import experiment_status as status


def task(index, group="depth-four", **changes):
    row = dict(id=f"{index + 1:064x}", seat=index, group=group, lemma=f"trial_{index}'",
               start=130, progress=165, steps=77)
    return dict(row, **changes)


class ExperimentStatus(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(cloud_trial, "_instance", side_effect=AssertionError("read only")))
        self.plan = dict(verification=True, minutes=2, script="private script")
        self.key = cloud_trial.digest(cloud_trial.encode(self.plan))
        self.folder = self.root / self.key
        self.folder.mkdir()
        self.job = dict(key=self.key, decision="approved", instance_id="private-instance",
                        started=100, expires=220, state="running")
        self.pool = dict(run="a" * 64, instance=self.job["instance_id"], start=120, expires=220)
        self.data = dict(run=self.pool["run"], at=180, seats=12, tasks=30, sources=5, pending=15,
                         drained=False, peak=12, refilled=3, checked=26, found=4, exhausted=7, failed=1,
                         active=[task(0), task(2), task(11, "width")], recent=[])
        cloud_trial.save(self.root / "verification30.json", self.key)
        cloud_trial.save(self.folder / "plan.json", self.plan)
        cloud_trial.save(self.folder / "job.json", self.job)
        cloud_trial.save(self.folder / "proof-pool.json", self.pool)
        self.save()

    def save(self, **changes):
        cloud_trial.save(self.folder / "proof-live.json", dict(self.data, **changes))

    def assert_invalid(self, now=200):
        self.assertIsNone(status.summary(self.root, now))
        self.assertEqual(status.sessions(self.root, now), [])

    def test_verified_activity_and_public_counters(self):
        self.save(recent=[{"id": "private historical task", "steps": 1000}])
        before = {p: p.read_bytes() for p in self.root.rglob("*.json")}
        agents = status.sessions(self.root, 200)
        result = status.summary(self.root, 200)
        self.assertEqual(result, dict(live=True, at=180, tasks=30, active=3, queued=15, delivered=11,
                                      refilled=3, checked=26, peak=12, expires=220, failed=1,
                                      tracks=2, sources=5, found=4, exhausted=7, drained=False))
        self.assertEqual(len({a["id"] for a in agents}), 3)
        for agent in agents:
            self.assertRegex(agent["id"], "^[a-f0-9]{8}$")
            self.assertEqual((agent["location"], agent["role"], agent["department"], agent["work"]),
                             ("cloud_vm", "子 Agent", "效率部", "research"))
            self.assertEqual(agent["model"], "Lean 4.19 · 自主证明程序")
            self.assertEqual((agent["state"], agent["start"], agent["end"]), ("running", 130, None))
            self.assertEqual(agent["events"][0][0], 165)
        for text in ("depth-four", "trial_0'", "77"):
            self.assertIn(text, agents[0]["task"])
        for secret in ("private", self.key, self.pool["run"], task(0)["id"]):
            self.assertNotIn(secret, json.dumps([agents, result]))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*.json")})

    def test_reused_seats_and_runs_have_distinct_task_ids(self):
        first = status.sessions(self.root, 200)[0]["id"]
        self.save(active=[task(0, seat=3, steps=78)])
        self.assertEqual(status.sessions(self.root, 200)[0]["id"], first)
        self.save(active=[task(1, seat=0)])
        self.assertNotEqual(status.sessions(self.root, 200)[0]["id"], first)
        cloud_trial.save(self.folder / "proof-pool.json", dict(self.pool, run="b" * 64))
        self.save(run="b" * 64)
        self.assertNotEqual(status.sessions(self.root, 200)[0]["id"], first)

    def test_known_proof_maintenance_never_supplies_research_seats(self):
        for stamp in (None, 180):
            cloud_trial.save(self.folder / "proof-pool.json", dict(self.pool, maintenance=True, stopped=stamp))
            report = status.summary(self.root, 200)
            self.assertEqual(status.sessions(self.root, 200), [])
            self.assertFalse(report["live"])
            self.assertEqual(report["active"], 0)
            self.assertTrue(report["maintenance"])
            self.assertEqual(report["stopped"], stamp is not None)

    def test_legacy_rewrites_and_stop_receipts_do_not_supply_active_sessions(self):
        for fields in (dict(source="b" * 64), dict(stopped=180), dict(stopped=190, maintenance=False)):
            with self.subTest(fields=fields):
                cloud_trial.save(self.folder / "proof-pool.json", dict(self.pool, **fields))
                report = status.summary(self.root, 200)
                self.assertTrue(report["maintenance"])
                self.assertEqual(report["stopped"], "stopped" in fields)
                self.assertEqual((report["active"], report["tracks"], report["live"]), (0, 0, False))
                self.assertEqual(status.sessions(self.root, 200), [])
        for fields in (dict(maintenance="true"), dict(maintenance=1), dict(maintenance=None),
                       dict(stopped=True), dict(stopped=99), dict(stopped=201)):
            with self.subTest(fields=fields):
                cloud_trial.save(self.folder / "proof-pool.json", dict(self.pool, **fields))
                self.assert_invalid()

    def test_legacy_and_expanded_queue_capacity_is_bound_to_the_run(self):
        for seats, reviews in ((12, 3), (120, 30)):
            with self.subTest(seats=seats):
                other_seats, other_reviews = (120, 30) if seats == 12 else (12, 3)
                pool = dict(self.pool, seats=seats, bundle="b"*64, maintenance=False)
                cloud_trial.save(self.folder / "proof-pool.json", pool)
                queue = dict(published=seats+27, ready=15, busy=seats, reviewing=0, dead=0,
                             retries=0, remaining=0, batches=2, review_slots=reviews, producer_at=180)
                data = dict(seats=seats, peak=seats, tasks=queue["published"], checked=4,
                            active=[task(0, state="search"), task(seats-1), task(1, progress=164)])
                self.save(**data, queue=queue)
                report = status.summary(self.root, 200)
                self.assertEqual((report["seats"], report["queue"]["review_slots"]), (seats, reviews))
                self.assertEqual((report["active"], report["queue"]["busy"]), (2, seats))
                self.assertEqual(len(status.sessions(self.root, 200)), 2)
                self.assertEqual(status.summary(self.root, 216)["active"], 0)
                for bad in (dict(busy=1), dict(busy=seats+1), dict(review_slots=other_reviews)):
                    self.save(**data, queue=dict(queue, **bad))
                    self.assert_invalid()
                self.save(**data, queue=queue)
                cloud_trial.save(self.folder / "proof-pool.json", dict(pool, seats=other_seats))
                self.assert_invalid()
                cloud_trial.save(self.folder / "proof-pool.json", dict(pool, review_slots=other_reviews))
                self.assert_invalid()

    def test_legacy_queue_retains_historical_leases_without_live_research(self):
        queue = dict(published=30, ready=15, busy=3, reviewing=1, dead=0,
                     retries=0, remaining=0, batches=1, review_slots=3, producer_at=180)
        self.save(queue=queue)
        for stop in (None, 180):
            cloud_trial.save(self.folder / "proof-pool.json",
                             dict(self.pool, seats=12, bundle="b"*64, stopped=stop))
            report = status.summary(self.root, 200)
            self.assertTrue(report["maintenance"])
            self.assertEqual(report["stopped"], stop is not None)
            self.assertEqual(report["queue"], queue)
            self.assertEqual((report["active"], report["live"]), (0, False))
            self.assertEqual(status.sessions(self.root, 200), [])

    def test_age_is_measured_per_task_and_snapshot(self):
        self.save(active=[task(0), task(1, "width", progress=164), task(2, progress=180)])
        self.assertEqual(status.summary(self.root, 200)["active"], 2)
        self.assertEqual(status.summary(self.root, 200)["tracks"], 1)
        self.assertEqual(len(status.sessions(self.root, 215)), 1)
        self.assertFalse(status.summary(self.root, 216)["live"])
        self.assertEqual(status.sessions(self.root, 216), [])

    def test_every_seat_requires_its_own_progress(self):
        self.save(active=[task(i) for i in range(12)])
        self.assertEqual(len(status.sessions(self.root, 200)), 12)
        self.save(at=201, active=[task(i) for i in range(12)])
        self.assertEqual(status.summary(self.root, 201)["active"], 0)
        self.assertEqual(status.sessions(self.root, 201), [])

    def test_expired_closed_or_drained_retains_delivery_history_only(self):
        for now, state, drained in ((220, "running", False), (200, "finished", False),
                                    (200, "running", True), (200, "failed", False)):
            with self.subTest(now=now, state=state, drained=drained):
                cloud_trial.save(self.folder / "job.json", dict(self.job, state=state))
                self.save(at=198, active=[task(0, progress=198)], drained=drained)
                self.assertEqual(status.sessions(self.root, now), [])
                row = status.summary(self.root, now)
                self.assertFalse(row["live"])
                self.assertEqual((row["active"], row["tracks"], row["delivered"]), (0, 0, 11))
                self.assertIs(row["drained"], drained)

    def test_only_valid_distinct_tasks_and_seats_count(self):
        self.save(active=[task(0), task(0, seat=1), task(2, seat=0), task(11)])
        self.assertEqual(len(status.sessions(self.root, 200)), 2)
        invalid = [dict(run="b" * 64), dict(id="x" * 64), dict(seat=True), dict(seat=-1), dict(seat=12),
                   dict(state="review"), dict(state="done"), dict(end=170),
                   dict(steps=False), dict(steps=0), dict(steps=1.0), dict(start=119),
                   dict(start=166), dict(progress=181), dict(progress=True), dict(group="../width"),
                   dict(group="Width"), dict(group="width1"), dict(lemma="unsafe/arg"),
                   dict(lemma="x\nscript"), dict(lemma="x;#eval"), dict(lemma="<script>")]
        for change in invalid:
            with self.subTest(change=change):
                self.save(active=[None, {}, task(1, **change), task(2)])
                self.assertEqual(status.summary(self.root, 200)["active"], 1)
                self.assertIn("trial_2'", status.sessions(self.root, 200)[0]["task"])

    def test_lease_binding_and_approval(self):
        for name, original, changes in (
            ("job", self.job, [dict(key="b" * 64), dict(decision="pending"), dict(started=121),
                               dict(started=True), dict(instance_id=None), dict(expires=221)]),
            ("proof-pool", self.pool, [dict(run="b" * 64), dict(instance="different"),
                                       dict(start=99), dict(start=181), dict(expires=221)]),
        ):
            path = self.folder / f"{name}.json"
            for change in changes:
                with self.subTest(name=name, change=change):
                    cloud_trial.save(path, dict(original, **change))
                    self.assert_invalid()
            cloud_trial.save(path, original)
        cloud_trial.save(self.folder / "job.json", dict(self.job, expires=221))
        cloud_trial.save(self.folder / "proof-pool.json", dict(self.pool, expires=221))
        self.assert_invalid()

    def test_incomplete_or_invalid_snapshot(self):
        for change in (dict(run="b" * 64), dict(at=201), dict(at=119), dict(drained=0),
                       dict(seats=12.0), dict(peak=13), dict(tasks=-1), dict(found=True),
                       dict(sources="bad"), dict(active={}), dict(active=[task(0)] * 13)):
            with self.subTest(change=change):
                self.save(**change)
                self.assert_invalid()
        for payload in ('{"run":', '{"at": NaN}', '[]'):
            (self.folder / "proof-live.json").write_text(payload)
            self.assert_invalid()
        (self.folder / "proof-live.json").unlink()
        self.assert_invalid()

    def test_pointer_and_hashed_plan_are_required(self):
        cloud_trial.save(self.folder / "plan.json", dict(self.plan, script="altered"))
        self.assert_invalid()
        plan = dict(self.plan, verification=1)
        key = cloud_trial.digest(cloud_trial.encode(plan))
        self.folder.rename(self.root / key)
        cloud_trial.save(self.root / key / "plan.json", plan)
        cloud_trial.save(self.root / key / "job.json", dict(self.job, key=key))
        cloud_trial.save(self.root / "verification30.json", key)
        self.assert_invalid()
        (self.root / "verification30.json").unlink()
        self.assert_invalid()
