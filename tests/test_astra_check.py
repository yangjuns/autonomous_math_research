"""Offline controls for the one-shot Astra audit. All state lives under a temp root."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

import funding
from lab import shift
from lab.providers import HTTPStatusError
from tools import astra_check as check


class AstraCheckTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.lab = Path(tmp)
        (self.lab / "funding").mkdir()
        (self.lab / "night-watch").mkdir()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch("budget_policy.current", return_value={"name": "fixture"}))
        self.enterContext(patch("builtins.print"))
        self.read_key = self.enterContext(patch.object(check.astra_access, "read_key", return_value="fake-test-key"))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("network forbidden")))
        self.post = self.enterContext(patch.object(check.api, "_post"))
        self.end = int(time.time()) + 3600
        self.window = dict(start=self.end - 7200, end=self.end, cap_nusd=900_000_000_000,
                           claims={"funding/" + "a" * 64: 898_940_000_000})
        funding.save(self.lab / "shift-budget.json", self.window)
        check.activate()
        self.key = funding.read(self.lab / check.POINTER)
        self.trial = self.lab / "funding" / self.key / "trial"
        self.read_key.assert_not_called()
        self.post.assert_not_called()

    def ledger(self):
        with closing(sqlite3.connect((self.trial / "lab.db").as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT id,bound,cost FROM model_calls ORDER BY rowid").fetchall()

    def answer(self, body, secret):
        index = self.post.call_count - 1
        request = json.loads(body)
        self.assertLessEqual(len(body), 4096)
        self.assertEqual(request["max_output_tokens"], 4096)
        self.assertEqual(request["service_tier"], "default")
        self.assertEqual(request["reasoning"], {"effort": "medium"})
        self.assertFalse(request["store"])
        self.assertEqual(request["tools"], [])
        self.assertIn(check.CASES[index][1], request["input"])
        # A second SQLite connection must observe the hold before any dispatch.
        self.assertEqual(self.ledger()[-1][1:], (check.RATE.bound, None))
        text = json.dumps(dict(supported=check.EXPECTED[index], advice="fixture"))
        return dict(model="gpt-6.3-astra", service_tier="default", status="completed", store=False,
                    usage=dict(input_tokens=100, output_tokens=200, total_tokens=300,
                               input_tokens_details=dict(cached_tokens=0, cache_write_tokens=0)),
                    output=[dict(type="message", role="assistant", status="completed",
                                 content=[dict(type="output_text", text=text)])])

    def test_one_grant_and_one_successful_batch(self):
        with self.assertRaises(PermissionError):
            check.activate()
        self.assertEqual(sum(shift.active()["claims"].values()), 899_990_000_000)
        self.assertEqual(funding.read(self.lab / check.POINTER), self.key)
        self.post.side_effect = self.answer
        check.main()
        rows = self.ledger()
        self.assertEqual(len(rows), 8)
        self.assertEqual(len({r[0] for r in rows}), 8)
        self.assertEqual(sum(r[2] for r in rows), 8 * 8_800_000)
        status = funding.read(self.lab / "night-watch/astra-status.json")
        self.assertEqual(status["active"], 0)
        self.assertIn("8/8", status["state"])
        with self.assertRaises(PermissionError):
            check.main()
        self.assertEqual(self.post.call_count, 8)
        self.assertEqual(self.ledger(), rows)

    def test_rejection_stops_batch_and_preserves_hold_on_restart(self):
        rejection = HTTPStatusError(429)
        rejection.code = "insufficient_quota"
        self.post.side_effect = rejection
        check.main()
        status = funding.read(self.lab / "night-watch/astra-status.json")
        self.assertEqual(status["active"], 0)
        self.assertIn("429", status["state"])
        self.assertIn("insufficient_quota", status["state"])
        rows = self.ledger()
        self.assertEqual([r[1:] for r in rows], [(check.RATE.bound, None)])
        with self.assertRaises(PermissionError):
            check.main()
        self.assertEqual(self.ledger(), rows)
        self.post.assert_called_once()

    def test_timeout_never_charged_as_success(self):
        self.post.side_effect = TimeoutError("secret-must-not-leak")
        check.main()
        self.assertEqual([r[1:] for r in self.ledger()], [(check.RATE.bound, None)])
        self.post.assert_called_once()
        for path in self.lab.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"secret-must-not-leak", path.read_bytes())
                self.assertNotIn(b"fake-test-key", path.read_bytes())

    def test_expired_shift_does_not_read_key_or_dispatch(self):
        with patch("time.time", return_value=self.end):
            check.main()
        self.assertEqual(self.ledger(), [])
        self.read_key.assert_not_called()
        self.post.assert_not_called()

    def test_insufficient_headroom_stops_before_next_reservation(self):
        def expensive(body, key):
            response = self.answer(body, key)
            response["usage"].update(input_tokens=8192, output_tokens=4096, total_tokens=12288,
                                     input_tokens_details=dict(cached_tokens=0, cache_write_tokens=8192))
            return response

        self.post.side_effect = expensive
        check.main()
        rows = self.ledger()
        self.assertEqual(len(rows), check.CAP // check.RATE.bound)
        self.assertTrue(all(cost == check.RATE.bound for _, _, cost in rows))
        self.assertLessEqual(sum(r[2] for r in rows), check.CAP)
        self.assertEqual(self.post.call_count, len(rows))
