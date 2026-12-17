"""All authorizations and calls here use a temporary fake shift and provider."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import funding
import backup
from lab import shift
from lab.providers import Provider
from lab.store import digest
import monitor
from tools import strong_budget as office


class StrongBudgetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name)
        self.start = int(time.time()) - 2
        self.end = self.start + 86400
        self.envelope = dict(start=self.start - 1800, end=self.end,
                             cap_nusd=office.CAP + 10, claims={"funding/" + "a"*64: 10})
        self.shift = self.lab / "shift-budget.json"
        funding.save(self.shift, self.envelope)
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch("budget_policy.current", return_value={"name": "test"}))
        self.enterContext(patch.object(Provider, "credential", return_value="fake-test-secret"))
        self.post = self.enterContext(patch.object(Provider, "post"))
        self.post.return_value = self.answer()
        self.bound = office._provider()[1].bound

    def activate(self, cap=office.CAP):
        self.key = office.activate(self.start, self.end, cap)
        self.folder = self.lab / "funding" / self.key
        self.work = self.folder / "trial"

    @staticmethod
    def answer():
        return dict(model="gemini-4-carbon", usage=dict(
            prompt_tokens=10, completion_tokens=4, total_tokens=20,
            prompt_tokens_details=dict(cached_tokens=1)),
            choices=[dict(finish_reason="stop", message=dict(content='{"ok": true}'))])

    def call(self, n=0, text="test-input"):
        return office.call(digest(str(n).encode()), "system", text)

    def test_single_grant_replay_and_ledger_compatibility(self):
        (self.lab / "funding").mkdir()
        current = self.lab / "funding/current.json"
        funding.save(current, "previous")
        self.activate()
        self.assertEqual(funding.read(current), "previous")
        self.assertEqual(funding.read(self.lab / "strong-office.json"), self.key)
        self.assertEqual(sum(shift.active()["claims"].values()), office.CAP + 10)
        with self.assertRaises(PermissionError):
            self.activate()
        first = self.call()
        self.assertEqual(first, dict(state="done", text='{"ok": true}', usd=236200 / 1e9))
        self.assertEqual(first, self.call())
        self.assertEqual(self.call(text="changed")["state"], "blocked")
        self.post.assert_called_once()
        payload, _ = self.post.call_args.args
        self.assertEqual(payload["reasoning_effort"], "high")
        self.assertEqual(payload["max_tokens"], 32768)
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        finance = monitor.finances(self.lab, 0, 0, 0)
        self.assertEqual(finance["latest_approved"], dict(cap=office.CAP, spent=236200, held=0))
        with closing(sqlite3.connect(self.work / "lab.db")) as db:
            self.assertEqual(db.execute("SELECT cost,bound FROM model_calls").fetchone(), (236200, self.bound))

    def test_timeout_held_and_never_dispatched_twice(self):
        self.activate(self.bound)
        self.post.side_effect = TimeoutError("fake-test-secret")
        self.assertEqual(self.call(), dict(state="held", text="", usd=None))
        self.assertEqual(self.call()["state"], "held")
        self.assertEqual(self.call(1)["state"], "blocked")
        self.post.assert_called_once()
        self.assertEqual(monitor.ledger(self.work), (0, self.bound, 1))
        self.assertFalse(any(b"fake-test-secret" in p.read_bytes()
                             for p in self.lab.rglob("*") if p.is_file()))

    def test_generic_controller_cannot_reuse_budget(self):
        self.activate()
        with closing(sqlite3.connect(self.work / "lab.db")) as db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("INSERT INTO model_calls(id,inputs,bound) VALUES('other','x',10)")
        self.assertEqual(self.call()["state"], "done")
        backup.check_db(self.work / "lab.db")

    def test_billing_violation_stops_later_calls(self):
        self.activate()
        self.post.return_value["usage"]["total_tokens"] = 8
        self.assertEqual(self.call()["state"], "held")
        self.assertEqual(self.call(1)["state"], "blocked")
        self.post.assert_called_once()

    def test_wrong_model_stops_later_calls(self):
        self.activate()
        self.post.return_value["model"] = "another-model"
        self.assertEqual(self.call()["state"], "held")
        self.assertEqual(self.call(1)["state"], "blocked")
        self.post.assert_called_once()

    def test_invalid_answers_billed_without_exposing_content(self):
        self.activate()
        for i, content in enumerate(["invalid", '{"secret":"fake-test-secret"}', "[]"]):
            self.post.return_value["choices"][0]["message"]["content"] = content
            self.assertEqual(self.call(i), dict(state="failed", text="", usd=236200 / 1e9))
        self.assertEqual(monitor.ledger(self.work), (236200 * 3, 0, 3))
        self.assertFalse(any(b"fake-test-secret" in p.read_bytes()
                             for p in self.lab.rglob("*") if p.is_file()))

    def test_shift_expiry_and_tampering(self):
        with self.assertRaises(PermissionError):
            office.activate(self.start, self.end + 1)
        self.activate()
        with patch("tools.strong_budget.time.time", return_value=self.end):
            self.assertEqual(self.call()["state"], "blocked")
        envelope = funding.read(self.shift)
        funding.save(self.shift, self.envelope)
        self.assertEqual(self.call()["state"], "blocked")
        funding.save(self.shift, envelope)
        decision = self.folder / "decision.json"
        funding.save(decision, dict(funding.read(decision), cap=999))
        self.assertEqual(self.call()["state"], "blocked")
        self.post.assert_not_called()

    def test_concurrent_reservation_and_dispatch_limit(self):
        self.activate()
        entered = threading.Barrier(13, timeout=15)
        release = threading.Event()

        def post(payload, secret):
            entered.wait()
            release.wait(15)
            return self.answer()

        self.post.side_effect = post
        with ThreadPoolExecutor(max_workers=12) as pool:
            futures = [pool.submit(self.call, i) for i in range(12)]
            try:
                entered.wait()
                self.assertEqual(monitor.ledger(self.work), (0, 12 * self.bound, 12))
                self.assertEqual(self.call()["state"], "held")
                self.assertEqual(self.call(12)["state"], "blocked")
            finally:
                release.set()
            for future in futures:
                self.assertEqual(future.result()["state"], "done")
        self.assertEqual(self.post.call_count, 12)
        with patch.object(office, "MAX_CALLS", 12):
            self.assertEqual(self.call(12)["state"], "blocked")
        self.assertEqual(monitor.ledger(self.work), (236200 * 12, 0, 12))
