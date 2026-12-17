"""Offline tests only. No real credentials, approvals, deployments or network."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import funding
from lab import shift
from lab.store import digest
import monitor
from tools import astra_budget as astra


class AstraBudgetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.object(shift, "LAB", self.root))
        self.enterContext(patch("budget_policy.current", return_value={"name": "fixture"}))
        self.credential = self.enterContext(patch.object(astra, "_read_key", return_value="fake-test-secret"))
        self.connect = self.enterContext(patch.object(astra.http.client, "HTTPSConnection"))
        self.conn = self.connect.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read.return_value = json.dumps(self.answer()).encode()
        self.start = int(time.time()) - 2
        self.end = self.start + 7200
        self.envelope = dict(start=self.start - 600, end=self.end, cap_nusd=900_000_000_000,
                             claims={"funding/" + "a"*64: 864_940_000_000})
        self.shift = self.root / "shift-budget.json"
        funding.save(self.shift, self.envelope)

    @staticmethod
    def answer():
        return dict(
            model="gpt-6.3-astra", service_tier="default", status="completed", store=False, tools=[],
            usage=dict(input_tokens=100, input_tokens_details=dict(cached_tokens=10, cache_write_tokens=20),
                       output_tokens=40, output_tokens_details=dict(reasoning_tokens=30), total_tokens=140),
            output=[dict(type="reasoning", summary=[]),
                    dict(type="message", role="assistant", status="completed",
                         content=[dict(type="output_text", text='{"review": "ok"}')])])

    def activate(self):
        self.key = astra.activate(self.start, self.end)
        self.folder = self.root / "funding" / self.key
        self.work = self.folder / "trial"
        self.credential.assert_not_called()
        self.connect.assert_not_called()

    def call(self, n=0, prompt="sanitized-review-brief"):
        return astra.call(digest(str(n).encode()), "review", prompt)

    def test_standalone_authority_request_replay_and_exact_billing(self):
        (self.root / "funding").mkdir()
        current = self.root / "funding/current.json"
        funding.save(current, "other-controller")
        self.activate()
        self.assertEqual(funding.read(current), "other-controller")
        self.assertEqual(funding.read(self.root / astra.POINTER), self.key)
        self.assertEqual(sum(shift.active()["claims"].values()), 898_940_000_000)
        with self.assertRaises(PermissionError):
            self.activate()
        result = self.call()
        self.assertEqual(result, dict(state="done", text='{"review": "ok"}',
                                      usd=2_364_000 / 1e9, http_status=None))
        self.assertEqual(result, self.call())
        self.assertEqual(self.call(prompt="swapped")["state"], "blocked")
        self.credential.assert_called_once()
        self.connect.assert_called_once_with("api.openai.com", timeout=420)
        self.conn.request.assert_called_once()
        method, path, raw, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/responses"))
        self.assertEqual(headers["Authorization"], "Bearer fake-test-secret")
        body = json.loads(raw)
        self.assertEqual(body["model"], "gpt-6.3-astra")
        self.assertEqual(body["service_tier"], "default")
        self.assertFalse(body["store"])
        self.assertEqual(body["max_output_tokens"], 16384)
        self.assertEqual(body["reasoning"], {"effort": "high"})
        self.assertEqual(body["text"]["format"], {"type": "json_object"})
        self.assertEqual(body["tools"], [])
        self.assertEqual(body["tool_choice"], "none")
        self.assertNotIn("prompt_cache_options", body)
        self.assertEqual(monitor.finances(self.root, 0, 0, 0)["latest_approved"],
                         dict(cap=astra.CAP, spent=2_364_000, held=0))
        for p in self.root.rglob("*"):
            if p.is_file():
                self.assertNotIn(b"fake-test-secret", p.read_bytes())
                self.assertNotIn(b"sanitized-review-brief", p.read_bytes())

    def test_expiry_credential_and_data_guards(self):
        with self.assertRaises(PermissionError):
            astra.activate(self.start, self.end + 1)
        self.activate()
        self.assertEqual(self.call(prompt="界" * 7000)["state"], "blocked")
        self.assertEqual(self.call(prompt={"raw_task": "private"})["state"], "blocked")
        self.assertEqual(self.call(prompt="sk-" + "z"*100)["state"], "blocked")
        with patch("tools.astra_budget.time.time", return_value=self.end):
            self.assertEqual(self.call()["state"], "blocked")
        self.credential.assert_not_called()
        self.credential.side_effect = PermissionError
        self.assertEqual(self.call()["state"], "blocked")
        self.connect.assert_not_called()
        self.assertEqual(monitor.ledger(self.work), (0, 0, 0))

    def test_isolation_and_ledger_integrity(self):
        self.activate()
        with closing(sqlite3.connect(self.work / "lab.db")) as db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("INSERT INTO model_calls(id,inputs,bound) VALUES('other','x',1)")
        decision = self.folder / "decision.json"
        original = funding.read(decision)
        funding.save(decision, dict(original, state="declined"))
        self.assertEqual(self.call()["state"], "blocked")
        funding.save(decision, original)
        funding.save(self.shift, self.envelope)
        self.assertEqual(self.call()["state"], "blocked")
        self.connect.assert_not_called()

    def check_hold(self, http_status=None):
        self.activate()
        result = self.call()
        self.assertEqual(result, dict(state="held", text="", usd=None, http_status=http_status))
        self.assertEqual(self.call(), result)
        self.assertEqual(self.call(1)["state"], "blocked")
        self.assertEqual(monitor.ledger(self.work), (0, 983_040_000, 1))
        self.conn.request.assert_called_once()

    def test_http_stop(self):
        self.response.status = 429
        self.response.read.return_value = b"not json"
        self.check_hold(429)
        self.response.read.assert_called_once_with(8193)

    def test_retain_only_whitelisted_error_fields(self):
        self.activate()
        self.response.status = 400
        self.response.read.return_value = json.dumps(dict(error=dict(
            message="fake-test-secret", code="unsupported_parameter", param="reasoning.effort"))).encode()
        result = self.call()
        self.assertEqual(result, dict(state="held", text="", usd=None, http_status=400,
                                      error_code="unsupported_parameter", param="reasoning.effort"))
        self.assertEqual(self.call(), result)
        self.assertFalse(any(b"fake-test-secret" in p.read_bytes()
                             for p in self.root.rglob("*") if p.is_file()))

    def test_unknown_error_fields_are_discarded(self):
        self.response.status = 429
        self.response.read.return_value = json.dumps(dict(error=dict(
            message="private", code="invalid_api_key fake-test-secret", param="not-allowed"))).encode()
        self.check_hold(429)

    def test_distinguish_quota_from_throttling(self):
        self.activate()
        self.response.status = 429
        self.response.read.return_value = b'{"error":{"code":"insufficient_quota","param":null}}'
        self.assertEqual(self.call()["error_code"], "insufficient_quota")
        self.assertEqual(self.call(1)["state"], "blocked")

    def test_authentication_stop(self):
        self.response.status = 401
        self.check_hold(401)

    def test_authorization_stop(self):
        self.response.status = 403
        self.check_hold(403)

    def test_unknown_transport_stop(self):
        self.conn.getresponse.side_effect = TimeoutError
        self.check_hold()

    def test_wrong_model_stop(self):
        self.response.read.return_value = json.dumps(dict(self.answer(), model="another")).encode()
        self.check_hold()

    def test_fast_mode_stop(self):
        self.response.read.return_value = json.dumps(dict(self.answer(), service_tier="priority")).encode()
        self.check_hold()

    def test_inconsistent_cache_stop(self):
        answer = self.answer()
        answer["usage"]["input_tokens_details"]["cache_write_tokens"] = 91
        self.response.read.return_value = json.dumps(answer).encode()
        self.check_hold()

    def test_unusable_answer_does_not_open_extra_slots(self):
        self.activate()
        self.response.read.return_value = json.dumps(dict(self.answer(), status="incomplete")).encode()
        self.assertEqual(self.call()["state"], "failed")
        self.assertEqual(self.call(1)["state"], "blocked")
        self.assertEqual(monitor.ledger(self.work), (2_364_000, 0, 1))

    def test_first_success_gates_parallelism_and_call_count(self):
        self.activate()
        with ThreadPoolExecutor(max_workers=2) as pool:
            for count in (1, 2):
                barrier = threading.Barrier(count + 1, timeout=8)
                release = threading.Event()

                def post():
                    barrier.wait()
                    release.wait(8)
                    return self.response

                self.conn.getresponse.side_effect = post
                futures = [pool.submit(self.call, 10*count+i) for i in range(count)]
                try:
                    barrier.wait()
                    self.assertEqual(monitor.ledger(self.work)[1], count * astra.ASTRA.bound)
                    self.assertEqual(self.call(5)["state"], "blocked")
                finally:
                    release.set()
                self.assertTrue(all(f.result()["state"] == "done" for f in futures))
        self.conn.getresponse.side_effect = None
        for i in range(29):
            self.assertEqual(self.call(100+i)["state"], "done")
        self.assertEqual(self.call(200)["state"], "blocked")
        self.assertEqual(self.connect.call_count, 32)
