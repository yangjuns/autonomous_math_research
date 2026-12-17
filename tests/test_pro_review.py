"""Offline, temporary ledgers and simulated Responses API traffic only."""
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
from lab import shift
from lab.store import digest, encode
from lab.providers import parse
from tools import pro_review as pro


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(shift, "LAB", self.root))
        self.enterContext(patch("budget_policy.current", return_value={"name": "fixture"}))
        self.credential = self.enterContext(patch.object(pro.astra_access, "read_key", return_value="test-key"))
        self.connect = self.enterContext(patch.object(pro.http.client, "HTTPSConnection"))
        self.conn = self.connect.return_value
        self.res = self.conn.getresponse.return_value
        self.res.status = 200
        self.output = dict(finding="交付不足", action="核对排队", verify="依据当日实际交付")
        self.answer = dict(
            model="gpt-6.3-astra", status="completed", service_tier="default", store=False, tools=[],
            usage=dict(input_tokens=100, output_tokens=40, total_tokens=140,
                       input_tokens_details=dict(cached_tokens=10, cache_write_tokens=20)),
            output=[dict(type="reasoning"), dict(type="message", role="assistant", status="completed",
                    content=[dict(type="output_text", text=encode(self.output).decode())])])
        self.res.read.return_value = encode(self.answer)
        self.start = int(time.time()) - 1
        self.end = self.start + 3600
        self.window = dict(start=self.start, end=self.end, cap_nusd=20_000_000_000,
                           claims={"funding/" + "a"*64: 4_000_000_000})
        funding.save(self.root / "shift-budget.json", self.window)

    def activate(self):
        key = pro.activate(self.start, self.end)
        self.assertEqual(key, funding.read(self.root / pro.POINTER))
        self.folder, self.plan = funding.load(self.root / "funding", key)
        self.credential.assert_not_called()
        self.connect.assert_not_called()

    def send(self, i=0, data=None):
        payload = dict(focus="workflow", metrics=dict(reviewed=i, eligible=False))
        return pro.call(digest(str(i).encode()), payload if data is None else data)

    def ledger(self):
        with closing(sqlite3.connect(self.folder / "trial/lab.db")) as db:
            return db.execute("SELECT cost,bound,breach FROM model_calls").fetchall()

    def test_exact_model_billing_and_replay(self):
        self.activate()
        self.assertEqual(sum(shift.active()["claims"].values()), self.window["cap_nusd"])
        self.assertEqual(self.plan["cap"], 16_000_000_000)
        self.assertEqual(self.plan["estimate"][-1], 14_745_600_000)
        self.assertEqual(self.plan["provider"]["model"], "gpt-6.3-astra")
        with self.assertRaises(PermissionError):
            pro.activate(self.start, self.end)
        result = self.send()
        self.assertEqual(result["state"], "done")
        self.assertEqual(parse(result["text"]), self.output)
        self.assertEqual(result["usd"], 0.002364)
        self.assertEqual(self.ledger(), [(2_364_000, 737_280_000, 0)])
        self.assertEqual(self.send(), result)
        self.assertEqual(self.send(data=dict(focus="queue", metrics={"queued": 1}))["state"], "blocked")
        self.assertEqual(self.send(9, dict(focus="workflow", metrics=dict(reviewed=0, eligible=False)))["state"],
                         "blocked")
        self.connect.assert_called_once_with("api.openai.com", timeout=900)
        method, path, raw, headers = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/responses"))
        body = parse(raw)
        self.assertEqual(body["model"], "gpt-6.3-astra")
        self.assertEqual(body["reasoning"], {"effort": "max"})
        self.assertEqual(body["service_tier"], "default")
        self.assertEqual(body["max_output_tokens"], 16384)
        self.assertFalse(body["store"])
        self.assertEqual((body["tools"], body["tool_choice"]), ([], "none"))
        self.assertEqual(body["text"]["format"], {"type": "json_object"})
        self.assertEqual(headers["Authorization"], "Bearer test-key")
        for f in self.folder.rglob("*"):
            if f.is_file():
                self.assertNotIn(b"test-key", f.read_bytes())
                self.assertNotIn(b"eligible", f.read_bytes())

    def test_scope_stop_grant_and_expiry(self):
        with self.assertRaises(PermissionError):
            pro.activate(self.start, self.end + 1)
        self.activate()
        for data in (None, "", {}, {"focus":"quality","metrics":{"raw_task":1}},
                     {"focus":"queue","metrics":{"queued":"private"}},
                     {"focus":"quality","metrics":{"nested":{"message":1}}},
                     {"focus":"invalid","metrics":{"ok":True}},
                     {"focus":"quality","metrics":{"k"+str(i):i for i in range(1000)}}):
            self.assertEqual(pro.call("a"*64, data)["state"], "blocked")
        self.assertEqual(pro.call("bad", {})["state"], "blocked")
        with patch.object(pro.time, "time", return_value=self.end):
            self.assertEqual(self.send()["state"], "blocked")
        (self.root / "STOP").touch()
        self.assertEqual(self.send()["state"], "blocked")
        (self.root / "STOP").unlink()
        funding.save(self.root / "shift-budget.json", self.window)
        self.assertEqual(self.send()["state"], "blocked")
        self.assertEqual(self.ledger(), [])
        self.credential.assert_not_called()
        self.connect.assert_not_called()

    def test_wrong_model_holds_without_retry(self):
        self.activate()
        self.res.read.return_value = encode(dict(self.answer, model="unexpected"))
        self.assertEqual(self.send()["state"], "held")
        self.assertEqual(self.send()["state"], "held")
        self.assertEqual(self.send(2)["state"], "blocked")
        self.assertEqual(self.ledger(), [(None, 737_280_000, 1)])
        self.conn.request.assert_called_once()

    def test_http_unbilled_and_redacted(self):
        self.activate()
        self.res.status = 429
        self.res.read.return_value = encode(dict(error=dict(code="insufficient_quota", message="test-key")))
        result = self.send()
        self.assertEqual(result["state"], "held")
        self.assertEqual(result["error_code"], "insufficient_quota")
        self.assertNotIn("test-key", str(result))
        self.assertEqual(self.send(), result)
        self.conn.request.assert_called_once()

    def test_invalid_answer_settles_and_stops(self):
        self.activate()
        self.answer["output"][-1]["content"][0]["text"] = encode(dict(self.output, finding="长"*161)).decode()
        self.res.read.return_value = encode(self.answer)
        self.assertEqual(self.send()["state"], "failed")
        self.assertEqual(self.send(1)["state"], "blocked")
        self.assertEqual(self.ledger(), [(2_364_000, 737_280_000, 0)])

    def test_one_then_ten_parallel_limit_and_total(self):
        self.activate()
        with ThreadPoolExecutor(10) as pool:
            for n in (1, 10):
                barrier = threading.Barrier(n+1, timeout=10)
                release = threading.Event()

                def response():
                    barrier.wait()
                    release.wait(10)
                    return self.res

                self.conn.getresponse.side_effect = response
                futures = [pool.submit(self.send, 20*n + i) for i in range(n)]
                try:
                    barrier.wait()
                    self.assertEqual(sum(cost is None for cost, _, _ in self.ledger()), n)
                    self.assertEqual(self.send(11)["state"], "blocked")
                finally:
                    release.set()
                self.assertTrue(all(f.result()["state"] == "done" for f in futures))
        self.conn.getresponse.side_effect = None
        for i in range(9):
            self.assertEqual(self.send(i)["state"], "done")
        self.assertEqual(self.send(11)["state"], "blocked")
        self.assertEqual(len(self.ledger()), 20)
        self.assertEqual(self.conn.request.call_count, 20)
