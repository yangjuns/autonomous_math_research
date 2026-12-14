import json
import os
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from lab import evaluation, formal, model_calls, pilot, verifier, workflow
from lab.providers import Provider
from lab.store import Store, digest, encode


def answer(decision="accept", fault=None, model="test"):
    text = json.dumps(
        {"decision": decision, "fault": fault, "explanation": "Checks line 1."}
    )
    return {
        "model": model,
        "usage": {
            "prompt_tokens": 20,
            "completion_tokens": 10,
            "total_tokens": 30,
            "prompt_tokens_details": {"cached_tokens": 5},
        },
        "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
    }


class Calibration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 120
        self.restart()
        self.local = Provider("local", "test", 50, port=18080)
        self.paid = Provider(
            "gemini",
            "test",
            50,
            input_limit=100,
            output_limit=50,
            input_nusd=2,
            cached_nusd=1,
            output_nusd=6,
        )
        self.folder = self.root / "private"
        self.folder.mkdir()
        controls = [
            ("written", "ok", {"claim": "one", "steps": ["first"]}),
            ("written", "1", {"claim": "two", "steps": ["second"]}),
            ("formal", "ok", {"claim": "three", "lean": "True", "term": "True.intro"}),
            (
                "formal",
                "term",
                {"claim": "four", "lean": "False", "term": "True.intro"},
            ),
        ]
        self.packet, self.key = evaluation.freeze(
            [
                {
                    "suite": suite,
                    "reason": reason,
                    "valid": reason == "ok",
                    "submission": submission,
                }
                for suite, reason, submission in controls
            ]
        )
        (self.folder / "packet.json").write_bytes(encode(self.packet))
        (self.folder / "key.json").write_bytes(encode(self.key))
        self.commit = digest(encode([self.packet, self.key]))

    def restart(self):
        self.s = Store(self.root / "run", clock=lambda: self.now)
        self.addCleanup(self.s.db.close)

    def budget(self, job=500, today=500, total=500):
        (self.s.root / "budget.json").write_bytes(
            encode({"per_job_nusd": job, "daily_nusd": today, "total_nusd": total})
        )

    def assess(self, trial):
        return evaluation.assess(self.s, self.folder, trial, self.commit)[0]

    def test_local_http_blind_replay_and_assessment(self):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, self.headers.get("Authorization"), body))
                sub = json.loads(body["messages"][1]["content"])
                fault = {"two": "1", "four": "term"}.get(sub["claim"])
                self.send_response(200)
                self.end_headers()
                self.wfile.write(encode(answer("reject" if fault else "accept", fault)))

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            provider = Provider("local", "test", 50, port=server.server_port)
            try:
                with patch.dict(os.environ, OPENAI_API_KEY="secret"):
                    trial = verifier.review(self.s, self.packet, provider, self.commit)
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(len(received), 4)
        for item, (path, auth, body) in zip(self.packet, received, strict=True):
            self.assertEqual(path, "/v1/chat/completions")
            self.assertIsNone(auth)
            self.assertEqual(body, provider.request(*verifier.prompt(item)))
            self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
            self.assertNotIn(item["id"], str(body))
            self.assertNotIn("tools", body)
            self.assertEqual(body["max_tokens"], 50)
        self.restart()
        self.assertEqual(
            trial, verifier.review(self.s, self.packet, provider, self.commit)
        )
        summary = self.assess(trial)
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["usage"]["input_tokens"], 80)
        self.assertNotIn("cases", summary)
        pilot.report(self.s)
        self.assertIn("false accepts 0/1", (self.s.root / "note.md").read_text())
        self.assertEqual(workflow.tick(self.s, True)["verifier"], summary)
        self.assertEqual(self.s.sql("SELECT count(*) FROM claims").fetchone()[0], 0)
        (self.folder / "key.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "changed controls"):
            self.assess(trial)

    def test_lean_cannot_rescue_a_false_acceptance(self):
        with patch.object(Provider, "post", return_value=answer()):
            trial = verifier.review(self.s, self.packet, self.local, self.commit)
        report = self.assess(trial)
        self.assertFalse(report["passed"])
        self.assertEqual(report["lean_disagreements"], 0)
        self.assertEqual(report["formal"]["flawed"]["false_acceptances"], 1)
        self.assertEqual(report["written"]["flawed"]["false_acceptances"], 1)
        with patch.object(formal, "verify", return_value={}):
            self.assertEqual(self.assess(trial)["lean_disagreements"], 1)

    def test_packet_validation_and_disclosure(self):
        with self.assertRaises(ValueError):
            verifier.plan(self.packet * 2, self.local, self.commit)
        with self.assertRaises(ValueError):
            verifier.plan([dict(self.packet[0], valid=False)], self.local, self.commit)
        trial = digest(encode(verifier.plan(self.packet, self.paid, self.commit)))
        self.budget()
        with patch.object(Provider, "post") as post:
            with self.assertRaises(PermissionError):
                verifier.review(self.s, self.packet, self.paid, self.commit)
            self.packet[0]["submission"]["claim"] += " changed"
            with self.assertRaises(PermissionError):
                verifier.review(self.s, self.packet, self.paid, self.commit, trial)
            post.assert_not_called()
        with self.assertRaises(ValueError):
            Provider("gemini", "test", 1)
        with self.assertRaises(ValueError):
            Provider("local", "test", 1, port=True)
        with self.assertRaises(ValueError):
            Provider("other", "test", 1)

    def test_budget_and_provider_contract(self):
        trial = digest(encode(verifier.plan(self.packet, self.paid, self.commit)))

        def paid():
            return verifier.review(self.s, self.packet, self.paid, self.commit, trial)

        with (
            patch.dict(os.environ, GEMINI_API_KEY="never-store-this"),
            patch("http.client.HTTPSConnection") as conn,
        ):
            with self.assertRaises(PermissionError):
                paid()
            conn.assert_not_called()
            self.budget(today=785, total=785)
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = encode(answer())
            self.assertEqual(paid(), trial)
            conn.assert_called_with("generativelanguage.googleapis.com", timeout=120)
            self.assertEqual(conn.return_value.request.call_count, 4)
            method, url, data, headers = conn.return_value.request.call_args.args
            self.assertEqual((method, url), ("POST", "/v1beta/openai/chat/completions"))
            self.assertEqual(headers["Authorization"], "Bearer never-store-this")
            self.assertEqual(json.loads(data)["max_tokens"], 50)
            self.assertEqual(model_calls.balance(self.s)["spent_nusd"], 380)
            self.assertFalse(
                any(
                    b"never-store-this" in p.read_bytes()
                    for p in self.s.objects.iterdir()
                )
            )
        self.assertEqual(self.assess(trial)["usage"]["cost_nusd"], 380)
        with self.assertRaises(RuntimeError):
            model_calls.settle(
                self.s, verifier.operation(trial, self.packet[0]["id"]), {}, 0
            )
        self.now += 86400
        self.restart()
        self.assertEqual(model_calls.balance(self.s)["today_nusd"], 0)
        with self.assertRaises(PermissionError):
            model_calls.reserve(self.s, "extra", "input", self.paid)
        self.budget(job=499, total=2000)
        with self.assertRaises(PermissionError):
            model_calls.reserve(self.s, "extra", "input", self.paid)

    def test_restart_holds_reservations_and_locks_slot(self):
        self.budget()
        s = self.s
        s.pause(True)
        with self.assertRaises(PermissionError):
            model_calls.reserve(s, "a", "input", self.paid)
        s.pause(False)
        pilot.seed(s)
        model_calls.reserve(s, "a", s.put({}), self.paid)
        self.restart()
        self.assertIsNone(self.s.lease())
        with self.assertRaisesRegex(RuntimeError, "occupied"):
            model_calls.reserve(self.s, "b", "input", self.paid)
        self.now += 86400
        self.restart()
        with self.assertRaisesRegex(RuntimeError, "unresolved"):
            model_calls.call(self.s, "a", self.paid, {}, "key")
        self.budget(total=1000)
        with self.assertRaises(PermissionError):
            model_calls.reserve(self.s, "b", "input", self.paid)
        self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 500)
        late = model_calls.settle(s, "a", {"text": "late"}, 95)
        self.assertEqual(late["error"], "expired")
        self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 0)
        self.assertIsNotNone(self.s.lease())

    def test_timeout_and_invalid_usage_stay_reserved(self):
        self.budget(today=2000, total=2000)
        bad = answer()
        bad["usage"]["prompt_tokens"] = -1
        with patch.object(Provider, "post", side_effect=[TimeoutError(), bad]):
            for i, error in enumerate(("timeout", "failed")):
                result = model_calls.call(self.s, str(i), self.paid, {}, "key")
                self.assertEqual(result["error"], error)
                self.assertNotIn("usage", result)
                self.assertNotIn("text", result)
        self.restart()
        self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 1000)
        self.assertEqual(
            verifier.verdict({"error": "timeout"}), {"decision": "timeout"}
        )

    def test_malformed_response_cannot_pass(self):
        for text in (
            "{}",
            "null",
            '{"decision":"accept"}',
            "[1]",
            '{"decision":"reject","decision":"accept","fault":null,"explanation":"yes"}',
            '{"decision":"accept","fault":null,"explanation":" "}',
        ):
            self.assertEqual(verifier.verdict({"text": text})["decision"], "abstain")
        response = answer()
        response["choices"][0]["finish_reason"] = "length"
        self.budget()
        with patch.object(Provider, "post", return_value=response):
            result = model_calls.call(self.s, "a", self.paid, {}, "key")
        self.assertEqual(result["error"], "failed")
        self.assertEqual(result["finish_reason"], "length")
        self.assertEqual(model_calls.balance(self.s)["spent_nusd"], 95)

    def test_reconcile_crash_and_timeout_once(self):
        self.budget(today=2000, total=2000)
        with patch.object(Provider, "post", side_effect=TimeoutError()):
            model_calls.call(self.s, "timed-out", self.paid, {}, "key")
        model_calls.reserve(self.s, "crash", self.s.put({}), self.paid)
        with self.assertRaises(RuntimeError):
            model_calls.reconcile(self.s, "crash", 0, "receipt")
        self.now += 86400
        self.restart()
        self.assertEqual(len(model_calls.outstanding(self.s)), 2)
        model_calls.reconcile(self.s, "crash", 0, "receipt A")
        model_calls.reconcile(self.s, "timed-out", 25, "receipt B")
        self.assertEqual(model_calls.balance(self.s)["spent_nusd"], 25)
        self.assertEqual(model_calls.outstanding(self.s), [])
        with self.assertRaises(ValueError):
            model_calls.reconcile(self.s, "timed-out", 0, "receipt C")
        with patch.object(Provider, "post") as post:
            self.assertEqual(
                model_calls.call(self.s, "crash", self.paid, {}, "key")["error"],
                "interrupted",
            )
            post.assert_not_called()

    def test_mismatched_model_blocks_paid_work(self):
        self.budget(today=3000, total=3000)
        with patch.object(Provider, "post", return_value=answer(model="other")):
            self.assertEqual(
                model_calls.call(self.s, "wrong", self.paid, {}, "key")["error"],
                "failed",
            )
        self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 500)
        with self.assertRaises(PermissionError):
            model_calls.reserve(self.s, "b", "input", self.paid)
        with patch.object(Provider, "post", return_value=answer()):
            self.assertIn("text", model_calls.call(self.s, "c", self.local, {}, None))

    def test_openai_and_optional_research_settings(self):
        p = Provider(
            "openai",
            "test",
            50,
            input_limit=100,
            output_limit=50,
            input_nusd=2,
            output_nusd=6,
        )
        settings = self.root / "settings.json"
        settings.write_bytes(encode({"openai_api_key": "one", "gemini_api_key": "two"}))
        self.assertEqual(p.credential(settings), "one")
        self.assertEqual(self.paid.credential(settings), "two")
        self.assertIsNone(self.local.credential(settings))
        request = p.request("system", {"data": "user"})
        self.assertFalse(request["store"])
        self.assertEqual(request["max_completion_tokens"], 50)
        self.assertEqual(p.usage(answer())["cost_nusd"], 100)
        with patch("http.client.HTTPSConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 307
            with self.assertRaises(OSError):
                p.post(request, "one")
            conn.assert_called_once_with("api.openai.com", timeout=120)
            conn.return_value.request.assert_called_once()

    def test_lean_unused_binder(self):
        self.assertIn("log", formal.verify("∀ n : Nat, n + 0 = n", "fun n => rfl"))

    def test_partial_run_and_wrong_reason_do_not_pass(self):
        manifest = verifier.plan(self.packet, self.local, self.commit)
        trial = self.s.put(manifest)
        partial = self.assess(trial)
        self.assertFalse(partial["passed"])
        self.assertEqual(partial["written"]["valid"]["missing"], 1)

        def respond(payload, key):
            claim = json.loads(payload["messages"][1]["content"])["claim"]
            fault = {"two": "2", "four": "term"}.get(claim)
            return answer("reject" if fault else "accept", fault)

        with patch.object(Provider, "post", side_effect=respond):
            verifier.review(self.s, self.packet, self.local, self.commit)
        summary = self.assess(trial)
        self.assertEqual(summary["written"]["flawed"]["wrong_reason"], 1)
        self.assertEqual(summary["written"]["flawed"]["false_acceptances"], 0)
        self.assertFalse(summary["passed"])
        with (
            patch.object(verifier, "WRITTEN", "changed rubric"),
            self.assertRaises(ValueError),
        ):
            self.assess(trial)

    def test_ceiling_breach_charges_actual_and_stops(self):
        response = answer()
        response["usage"] = {
            "prompt_tokens": 110,
            "completion_tokens": 50,
            "total_tokens": 160,
        }
        self.budget(today=2000, total=2000)
        with patch.object(Provider, "post", return_value=response):
            result = model_calls.call(self.s, "breach", self.paid, {}, "key")
        self.assertEqual(result["error"], "failed")
        self.restart()
        self.assertEqual(model_calls.balance(self.s)["spent_nusd"], 520)
        with self.assertRaises(PermissionError):
            model_calls.reserve(self.s, "extra", "input", self.paid)
