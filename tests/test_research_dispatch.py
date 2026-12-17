"""All four dispatch pools run independently, with no model or network."""

from concurrent.futures import wait
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase

from tests.test_research_pools import FakeBilling, Topics
from tools import research_dispatch as dispatch
from tools import research_pools as original


class SplitPools(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.billing = FakeBilling()
        self.topics = Topics()
        self.topics.total = 60
        self.s = dispatch.Scheduler(self.root, self.billing, self.topics)
        self.addCleanup(self.finish)

    def finish(self):
        for gate in self.billing.gates.values():
            gate.set()
        self.s.close()

    def cycle(self):
        self.s.tick()
        self.assertFalse(wait(self.s.pending, timeout=3).not_done)
        self.s.harvest()

    def status(self):
        return dispatch.snapshot(self.root)

    def test_six_slots_both_backlogs_preserve_operation_ids(self):
        for _ in range(3):
            self.cycle()
        self.billing.gates = {k: Event() for k in ("screen", "review")}
        self.s.tick()
        self.assertIsNot(self.s.workers["screener"], self.s.workers["reviewer"])
        busy = self.status()["pools"]
        self.assertEqual(busy["screener"], {"limit": 3, "active": 3})
        self.assertEqual(busy["reviewer"], {"limit": 3, "active": 3})
        self.assertEqual(
            len(
                [
                    f
                    for f, r in self.s.pending.items()
                    if r["stage"] in ("screen", "review")
                ]
            ),
            6,
        )
        # No final-review result is available. The next three screens can run.
        self.billing.gates["screen"].set()
        wait(
            [f for f, r in self.s.pending.items() if r["stage"] != "review"], timeout=3
        )
        self.s.tick()
        wait(
            [f for f, r in self.s.pending.items() if r["stage"] != "review"], timeout=3
        )
        self.s.harvest()
        self.assertEqual(self.status()["pools"]["reviewer"]["active"], 3)
        self.assertEqual(self.status()["queue"]["review"], 6)
        self.assertEqual(self.status()["queue"]["ready"], 3)
        self.assertEqual(len(set(self.billing.calls)), len(self.billing.calls))

    def test_screen_saturation_cannot_hold_up_final_votes(self):
        for _ in range(3):
            self.cycle()
        self.billing.gates["screen"] = Event()
        self.s.tick()
        wait(
            [f for f, r in self.s.pending.items() if r["stage"] != "screen"], timeout=3
        )
        self.s.harvest()
        self.assertEqual(self.status()["pools"]["screener"]["active"], 3)
        self.assertEqual(self.status()["totals"]["accepted"], 3)
        self.assertEqual(self.status()["pools"]["reviewer"]["active"], 0)

    def test_existing_queue_pause_and_legacy_seats(self):
        self.s.close()
        self.s = original.Scheduler(self.root, self.billing, self.topics)
        for _ in range(3):
            self.cycle()
        self.s.close()
        self.s = dispatch.Scheduler(self.root, self.billing, self.topics)
        self.s.tick(paused=True)
        self.assertEqual(self.status()["queue"]["review"], 3)
        self.assertEqual(self.status()["queue"]["screen"], 3)
        self.assertFalse(self.s.pending)
        self.s.tick(legacy={"screener": 2, "reviewer": 1})
        self.assertEqual(self.status()["pools"]["screener"]["active"], 1)
        self.assertEqual(self.status()["pools"]["reviewer"]["active"], 2)
        self.assertEqual(self.status()["queue"]["screen"], 2)
        self.assertEqual(self.status()["queue"]["review"], 1)
