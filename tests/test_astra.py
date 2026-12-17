"""Offline checks only. No API credentials required."""
import contextlib
import io
import tempfile
import unittest
from unittest.mock import patch

import astra
from lab import model_calls
from lab.store import Store, encode


def answer():
    return {
        "model": astra.MODEL,
        "reasoning": {"effort": "max"},
        "service_tier": "fast",
        "usage": {"input_tokens": 500, "output_tokens": 1000, "total_tokens": 1500},
        "status": "completed",
        "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "An unverified derivation"}
        ]}],
    }


class AstraTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.s = Store(directory.name)
        self.addCleanup(self.s.db.close)
        self.budget(astra.CAP)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def budget(self, amount):
        (self.s.root / "budget.json").write_bytes(encode({
            "per_job_nusd": amount, "daily_nusd": amount, "total_nusd": amount
        }))

    def test_single_model_and_no_replay(self):
        with patch("astra.post", return_value=answer()) as post:
            astra.run(self.s, "fake")
            astra.run(self.s, "fake")
            self.assertEqual(post.call_count, len(astra.STAGES))
            for call in post.call_args_list:
                body, key = call.args
                self.assertEqual(key, "fake")
                self.assertEqual(body["model"], "gpt-6.3-astra")
                self.assertEqual(body["reasoning"], {"effort": "max"})
                self.assertEqual(body["service_tier"], "fast")
                self.assertFalse(body["store"])
                self.assertNotIn("tools", body)
            self.assertIn("An unverified derivation", post.call_args.args[0]["input"])

    def test_no_fallback_on_wrong_tier_model_or_effort(self):
        for change in (dict(service_tier="default"), dict(model="other"),
                       dict(reasoning={"effort": "high"})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                astra.charge(answer() | change, 1000, 2000)

    def test_budget_refusal_precedes_network(self):
        self.budget(5)
        with patch("astra.post") as post, self.assertRaises(model_calls.BudgetRefusal):
            astra.run(self.s, "fake")
        post.assert_not_called()

    def test_timeout_is_not_retried(self):
        with patch("astra.post", side_effect=TimeoutError) as post:
            astra.run(self.s, "fake")
            astra.run(self.s, "fake")
            post.assert_called_once()
        self.assertGreater(model_calls.balance(self.s)["reserved_nusd"], 0)

    def test_preserve_429_hold(self):
        with patch("astra.post", return_value={"http_status": 429}), patch(
            "astra.time.monotonic", side_effect=[0, 22000]
        ):
            astra.run(self.s, "fake")
        hold = model_calls.balance(self.s)["reserved_nusd"]
        self.assertGreater(hold, 0)
        with patch("astra.post", return_value=answer()) as post:
            astra.run(self.s, "fake")
        self.assertEqual(post.call_count, len(astra.STAGES))
        balance = model_calls.balance(self.s)
        self.assertEqual(hold, balance["reserved_nusd"])
        self.assertLessEqual(hold + balance["spent_nusd"], astra.CAP)

    def test_never_log_error_body(self):
        with patch("astra.http.client.HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 429
            response.getheader.return_value = "5"
            response.read.return_value = encode({"error": {
                "code": "credit_balance_exhausted", "message": "secret",
            }})
            self.assertEqual(astra.post({}, "fake"), {
                "http_status": 429, "retry_seconds": 5, "code": "credit_balance_exhausted",
            })
