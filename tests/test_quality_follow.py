import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch

from tools import quality_follow as f
from tools import quality_handoff as h


class Dispatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.key = "1" * 64
        self.summary = f.interval_summary([(1, 10)] * 9 + [(2, 30)])
        self.grant = {"start": 1000, "expires": 5000}
        self.state = {"key": self.key, "history": [], "events": {}, "verified": self.summary}
        self.batch = {
            "model": "GPT-6.3 Astra",
            "effort": "max",
            "active": 0,
            "completed": 11,
            "failed": 0,
            "held": 0,
        }
        self.enterContext(patch.object(f.shift, "LAB", self.folder))
        f.funding.save(self.folder / f.pro_review.POINTER, self.key)
        self.enterContext(patch.object(f.pro_status, "read", return_value=self.batch))
        self.enterContext(
            patch.object(f, "sample", side_effect=lambda t: [{"lag": 600, "at": t, "local": 20}])
        )
        self.call = self.enterContext(
            patch.object(f.pro_review, "call", return_value={"state": "done", "text": "private"})
        )

    def tick(self, t=2000):
        return f.tick(self.state, self.key, self.grant, self.folder, t)

    def test_one_free_seat_starts_next_without_waiting_for_the_slowest(self):
        started = Event()

        def send(k, payload):
            if k == "first":
                self.assertTrue(started.wait(3))
            elif k == "last":
                started.set()
            return {"state": "done"}

        self.assertEqual(
            len(h.drain([(name, {}) for name in ("first", "second", "last")], send, 2)), 3
        )

    def test_independent_triggers_dedup_evidence_no_free_text(self):
        self.assertTrue(self.tick())
        self.assertEqual(self.call.call_count, 1)
        self.state = f.funding.read(self.folder / f.STATE)
        self.assertFalse(self.tick(2060))
        self.assertEqual(self.call.call_count, 2)
        self.assertFalse(self.tick(2120))
        self.assertEqual(self.call.call_count, 2)
        for (op, prompt), _ in self.call.call_args_list:
            self.assertTrue(f.pro_review._body(prompt))
            self.assertTrue(all(type(v) in (int, float, bool) for v in prompt["metrics"].values()))
        self.assertNotIn("private", (self.folder / f.STATE).read_text())

    def test_saturated_waits_no_automatic_retry_on_error(self):
        self.batch.update(active=10, completed=9)
        self.assertTrue(self.tick())
        self.call.assert_not_called()
        self.batch.update(active=9)
        self.call.return_value = {"state": "held"}
        self.assertFalse(self.tick(2060))
        self.assertFalse(self.tick(2120))
        self.assertEqual(self.call.call_count, 1)

    def test_no_fresh_evidence_no_work(self):
        self.state["verified"] = f.interval_summary([(1, 2)] * 10)
        self.assertTrue(self.tick())
        self.assertTrue(self.tick(3000))
        self.call.assert_not_called()
        with self.assertRaises(ValueError):
            f.interval_summary([(1, 2)] * 9)
        with self.assertRaises(ValueError):
            f.interval_summary([(2, 1)] * 10)

    def test_stop_expiration_changed_grant_and_budget(self):
        for t in (900, 4100, 4900):
            self.assertFalse(self.tick(t))
        flag = self.folder / "STOP"
        flag.touch()
        self.assertFalse(self.tick())
        flag.unlink()
        for updates in ({"completed": 20}, {"held": 1}, {"failed": 1}, {"effort": "high"}):
            with patch.dict(self.batch, updates):
                self.assertFalse(self.tick())
        f.funding.save(self.folder / f.pro_review.POINTER, "0" * 64)
        self.assertFalse(self.tick())
        self.call.assert_not_called()
