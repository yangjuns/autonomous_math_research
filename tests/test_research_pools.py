"""Local deterministic tests of the event loop. No credentials or network."""

import time
import unittest
from concurrent.futures import wait
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from lab import shift
from tools import hypothesis_dispatch, hypothesis_handoff
from tools import research_pools as pools


class FakeBilling:
    RATE = SimpleNamespace(timeout=900)

    def __init__(self):
        self.calls = []
        self.gates = {}
        self.results = {}
        self.until = time.time() + 5000
        self.armed = True

    def ready(self):
        return self.armed

    def activate(self, uid, question, connection, stop, depth, *, basis):
        return uid

    def expires(self, key):
        return self.until

    def call(self, key, op, prompt):
        self.calls.append((key, op))
        if op in self.gates:
            self.gates[op].wait(8)
        return self.results.get((key, op), {"state": "done", "answer": prompt})

    def recover(self, key, op, prompt):
        return self.results.get((key, op), {"state": "held"})


class Topics:
    total = 1
    decisive = True
    accept = True
    duplicate = False

    def seed(self, index, feedback, *, objections):
        self.last = feedback, objections
        if index < self.total:
            return {
                "question": f"private-{index}",
                "connection": "test",
                "stop": "stop",
                "basis": "test",
            }

    def prompt(self, stage, seed, **kwargs):
        return {"goal": seed["question"], "stage": stage}

    def validate(self, stage, answer, **kwargs):
        assert stage == answer["stage"]
        return {
            "key": "same" if self.duplicate else answer["goal"],
            "goal": answer["goal"],
            "priority": 7,
            "decisive": self.decisive,
            "accepted": self.accept,
        }


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.b = FakeBilling()
        self.t = Topics()
        self.s = pools.Scheduler(self.root, self.b, self.t)
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for gate in self.b.gates.values():
            gate.set()
        self.s.close()

    def cycle(self, n=1):
        for _ in range(n):
            self.s.tick()
            self.assertFalse(wait(self.s.pending, timeout=2).not_done)
            self.s.harvest()

    def status(self):
        return pools.snapshot(self.root)

    def test_exclusive_and_legacy_cutover(self):
        with (
            pools.exclusive(self.root),
            self.assertRaises(BlockingIOError),
            pools.exclusive(self.root),
        ):
            self.fail()
        with patch.object(shift, "LAB", self.root):
            pools.home().mkdir()
            (pools.home() / "primary.json").touch()
            with self.assertRaises(PermissionError):
                hypothesis_handoff.handoff(None)
            with self.assertRaises(hypothesis_dispatch.Refused):
                hypothesis_dispatch.dispatch("0" * 64)

    def test_persistent_autonomous_chain_and_feedback(self):
        self.cycle(2)
        self.assertEqual(self.status()["queue"]["ready"], 1)
        self.s.close()
        self.s = pools.Scheduler(self.root, self.b, self.t)
        self.cycle(3)
        self.assertEqual(self.status()["totals"]["accepted"], 1)
        self.assertEqual(
            [op for _, op in self.b.calls], ["thinker", "screen", "research1", "review"]
        )
        self.assertEqual(self.t.last[0][0]["stage"], "researcher")
        self.assertNotIn("private", str(self.status()))

    def test_old_calls_count_against_their_actual_role(self):
        self.t.total = 6
        self.s.tick(legacy={"thinker": 2})
        self.assertEqual(len(self.s.pending), 1)
        wait(self.s.pending, timeout=2)
        self.s.tick(legacy={"reviewer": 3})
        self.assertEqual(self.status()["queue"]["screen"], 1)
        self.assertEqual(self.status()["pools"]["thinker"]["active"], 3)

    def test_history_does_not_strand_the_producer(self):
        from tools.pool_topics import HistoricalSeed

        self.t.total = 2
        original = self.t.seed

        def after_history(index, feedback, **kw):
            if index == 0:
                raise HistoricalSeed
            return original(index, feedback, **kw)

        with patch.object(self.t, "seed", side_effect=after_history):
            self.cycle()
        self.assertEqual(len(self.b.calls), 1)
        self.assertEqual(
            self.s.sql("SELECT goal FROM pool_jobs").fetchone()[0], "private-1"
        )

    def test_resume_only_after_proving_no_send(self):
        with (
            patch.object(self.b, "call", return_value={"state": "blocked"}),
            patch.object(self.b, "recover", return_value={"state": "unsent"}),
        ):
            self.cycle(2)
        self.assertEqual(self.status()["state"], "paused")
        self.assertEqual(self.status()["totals"]["held"], 0)
        key = self.s.sql("SELECT grant_key FROM pool_jobs").fetchone()[0]
        self.s.sql("UPDATE pool_control SET resume_after=0")
        self.cycle()
        self.assertEqual(self.b.calls, [(key, "thinker")])

    def test_success_produces_next_generation_without_external_dispatch(self):
        first = self.t.seed

        def from_feedback(index, feedback, **kw):
            self.t.total = 2 if feedback else 1
            return first(index, feedback, **kw)

        with patch.object(self.t, "seed", side_effect=from_feedback):
            self.cycle(9)
        self.assertEqual(self.status()["totals"]["accepted"], 2)
        self.assertEqual(len(set(self.b.calls)), 8)

    def test_independent_executors(self):
        self.t.total = 60
        self.cycle(2)
        for op in ("research1", "screen", "thinker"):
            self.b.gates[op] = Event()
        self.s.tick()
        self.assertEqual(
            [x["active"] for x in self.status()["pools"].values()], [3, 3, 3]
        )
        for op in ("screen", "thinker"):
            self.b.gates[op].set()
        for _ in range(3):
            wait(
                [f for f, r in self.s.pending.items() if r["stage"] != "research"],
                timeout=2,
            )
            self.s.tick()
        p = self.status()["pools"]
        self.assertEqual([p[k]["active"] for k in pools.LIMITS], [3, 10, 3])
        self.assertEqual(len(self.s.pending), 16)

    def test_duplicate_and_rejected_design_never_reach_research(self):
        self.t.accept = False
        self.t.total = 3
        self.t.duplicate = True
        self.cycle(4)
        self.assertEqual(self.status()["totals"]["rejected"], 3)
        self.assertEqual([op for _, op in self.b.calls], ["thinker"] * 3 + ["screen"])
        self.assertEqual(len(self.t.last[1]), 1)

    def test_inconclusive_review_does_not_promote(self):
        self.t.decisive = False
        self.cycle(8)
        self.assertEqual(
            [op for _, op in self.b.calls],
            [
                "thinker",
                "screen",
                "research1",
                "research2",
                "research3",
                "research4",
                "review",
            ],
        )
        self.assertEqual(self.status()["totals"]["rejected"], 1)
        self.assertFalse(self.t.last[0])

    def test_expired_grant_pause_and_no_credential_retry(self):
        self.b.armed = False
        self.cycle()
        self.assertFalse(self.b.calls)
        self.b.armed = True
        self.cycle()
        self.b.until = time.time()
        self.cycle(2)
        self.assertEqual(self.status()["totals"]["failed"], 1)
        self.assertEqual(len(self.b.calls), 1)

    def test_crash_after_send_does_not_replay(self):
        self.cycle()
        self.s.sql("UPDATE pool_jobs SET state='busy',stage='thinker',prompt='{}'")
        self.s.recover()
        self.cycle()
        self.assertEqual(self.status()["state"], "paused")
        self.assertEqual(self.status()["totals"]["held"], 1)
        self.assertEqual(len(self.b.calls), 1)

    def test_recover_settled_receipt_exactly_once(self):
        self.s.tick()
        f, row = next(iter(self.s.pending.items()))
        self.b.results[row["uid"], "thinker"] = f.result(timeout=2)
        self.s.pending.clear()
        self.s.recover()
        self.s.recover()
        self.cycle(3)
        self.assertEqual(len(self.b.calls), 4)
        self.assertEqual(self.status()["totals"]["accepted"], 1)

    def test_backpressure_and_priority(self):
        self.t.total = 15
        self.s.low, self.s.high = 2, 4
        for _ in range(6):
            self.s.tick(legacy={"researcher": 10})
            wait(self.s.pending, timeout=2)
        self.assertEqual(self.status()["queue"]["ready"], 4)
        self.assertEqual(len(self.b.calls), 8)
        uid = self.b.calls[1][0]
        self.s.sql("UPDATE pool_jobs SET priority=10 WHERE uid=?", (uid,))
        self.s.tick(legacy={"researcher": 9})
        self.assertEqual(next(iter(self.s.pending.values()))["uid"], uid)
        self.assertEqual(self.status()["pools"]["thinker"]["active"], 0)
        self.cycle(3)
        self.assertGreater(len(self.b.calls), 16)

    def test_settled_failure_release_and_drain_before_upgrade(self):
        self.t.total = 8
        with patch.object(
            self.b, "call", return_value={"state": "failed", "usd": 0.65}
        ):
            self.cycle()
            self.assertEqual(self.status()["totals"]["failed"], 3)
            self.s.tick()
            wait(self.s.pending, timeout=2)
            self.s.tick(paused=True)
        self.assertEqual(self.status()["totals"]["failed"], 6)
        self.assertEqual(self.status()["state"], "paused")
        self.assertEqual(self.s.sql("SELECT cursor FROM pool_control").fetchone()[0], 6)
        self.s.close()
        self.s = pools.Scheduler(self.root, self.b, self.t)
        self.cycle(5)
        self.assertEqual(self.status()["totals"]["accepted"], 2)
        self.assertEqual(
            self.s.sql("SELECT count(DISTINCT uid) FROM pool_jobs").fetchone()[0], 8
        )
