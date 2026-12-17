import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import funding
import monitor


class FundingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "funding"
        self.key = funding.prepare(self.root)

    def test_scope_immutable_and_rejection_final(self):
        totals = monitor.finances(self.root.parent, 0, 0, 0)
        self.assertIsNone(totals["latest_approved"])
        self.assertEqual(totals["approved_cap"], 0)
        self.assertEqual(funding.view(self.root)["state"], "pending")
        with self.assertRaises(ValueError):
            funding.action(self.key, "start", self.root)
        with self.assertRaises(ValueError):
            funding.action("a" * 64, "approved", self.root)
        funding.action(self.key, "declined", self.root)
        self.assertEqual(monitor.finances(self.root.parent, 0, 0, 0)["approvals"], 0)
        with self.assertRaises(ValueError):
            funding.action(self.key, "approved", self.root)
        with self.assertRaises(ValueError):
            funding.action(self.key, "start", self.root)

    def test_single_use_budget_and_offline_dispatch(self):
        with patch.object(funding.subprocess, "Popen") as start:
            result = funding.action(self.key, "approved", self.root)
            self.assertEqual(result["state"], "starting")
            self.assertEqual(
                funding.read(self.root / self.key / "decision.json")["state"],
                "approved",
            )
            with self.assertRaises(ValueError):
                funding.action(self.key, "approved", self.root)
            start.assert_called_once()
            with self.assertRaises(ValueError):
                funding.action(self.key, "start", self.root)
        stub = {
            "model": "gemini-4-carbon",
            "usage": {
                "prompt_tokens": 500,
                "completion_tokens": 100,
                "total_tokens": 600,
            },
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps(
                            {"result": "a", "argument": "b", "gap": "c"}
                        )
                    },
                }
            ],
        }
        preview = funding.view(self.root)
        self.assertIn("3-SAT", preview["title"])
        self.assertEqual(preview["files"], list(funding.FILES))
        self.assertEqual(preview["workers"], 4)
        self.assertGreaterEqual(preview["cap"], preview["reservation"] * 4)
        barrier = threading.Barrier(4, timeout=8)

        def simultaneous(body, credential):
            self.assertEqual(body["max_tokens"], 16384)
            barrier.wait()
            return stub.copy()

        with (
            patch.object(funding.Provider, "credential", return_value="unused"),
            patch.object(funding.Provider, "post", side_effect=simultaneous) as post,
        ):
            funding.execute(self.key, self.root)
            self.assertEqual(post.call_count, 4)
            with self.assertRaises(PermissionError):
                funding.execute(self.key, self.root)
        self.assertEqual(funding.view(self.root)["state"], "finished")
        self.assertEqual(funding.view(self.root)["verified"], 0)
        folder = self.root / self.key
        mapping = funding.read(folder / "dispatch.json")
        results = funding.read(folder / "summary.json")["answers"]
        self.assertEqual([mapping[row["operation"]] for row in results], list(range(4)))
        self.assertEqual(funding.read(self.root / self.key / "trial/budget.json"), {})
        costs = monitor.finances(self.root.parent, 500, 100, 1)
        self.assertEqual(costs["spent"], 16_000_500)
        self.assertEqual(costs["held"], 100)
        self.assertEqual(costs["approved_cap"], preview["cap"])
        self.assertEqual(costs["latest_approved"], {
            "cap": preview["cap"], "spent": 16_000_000, "held": 0,
        })
        key = funding.prepare(self.root, scale=True)
        for state in ("pending", "declined"):
            if state == "declined":
                funding.action(key, state, self.root)
            self.assertEqual(monitor.finances(self.root.parent, 500, 100, 1), costs)

    def test_concurrent_approval_dispatches_once(self):
        from concurrent.futures import ThreadPoolExecutor

        def approve(_):
            try:
                return funding.action(self.key, "approved", self.root)["state"]
            except ValueError:
                return "conflict"

        with (
            patch.object(funding.subprocess, "Popen") as start,
            ThreadPoolExecutor(6) as pool,
        ):
            self.assertCountEqual(
                pool.map(approve, range(6)), ["starting"] + 5 * ["conflict"]
            )
            start.assert_called_once()

    def test_recover_only_unclaimed_combined_approval(self):
        folder = self.root / self.key
        with patch.object(funding.subprocess, "Popen") as start:
            funding.recover_start(self.root)
            start.assert_not_called()
            with patch.object(funding, "_launch"):
                funding.action(self.key, "approved", self.root)
            funding.recover_start(self.root)
            start.assert_called_once()
            self.assertEqual(funding.view(self.root)["state"], "starting")
            job = funding.read(folder / "job.json")
            funding.save(folder / "job.json", dict(job, state="running"))
            funding.recover_start(self.root)
            start.assert_called_once()

    def test_historical_approval_has_no_automatic_authority(self):
        folder = self.root / self.key
        funding.save(
            folder / "decision.json",
            {
                "state": "approved",
                "key": self.key,
                "time": 1,
                "cap": funding.CAP,
            },
        )
        with patch.object(funding.subprocess, "Popen") as start:
            funding.recover_start(self.root)
            start.assert_not_called()

    def test_spawn_failure_is_terminal(self):
        with patch.object(funding.subprocess, "Popen", side_effect=OSError) as start:
            with self.assertRaises(OSError):
                funding.action(self.key, "approved", self.root)
            self.assertEqual(funding.view(self.root)["state"], "failed")
            with self.assertRaises(ValueError):
                funding.action(self.key, "approved", self.root)
            start.assert_called_once()

    def test_change_before_or_after_approval_blocks_dispatch(self):
        with (
            patch.object(funding, "identity", return_value=[]),
            patch.object(funding.subprocess, "Popen") as start,
        ):
            self.assertEqual(funding.view(self.root)["state"], "stale")
            with self.assertRaises(ValueError):
                funding.action(self.key, "approved", self.root)
            start.assert_not_called()
        with patch.object(funding.subprocess, "Popen"):
            funding.action(self.key, "approved", self.root)
        with (
            patch.object(funding, "identity", return_value=[]),
            self.assertRaises(PermissionError),
        ):
            funding.execute(self.key, self.root)
        self.assertEqual(funding.view(self.root)["state"], "failed")

    def test_same_origin_and_token_required(self):
        server = monitor.ThreadingHTTPServer(("127.0.0.1", 0), monitor.Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)

        def post(origin, token, choice="approve_and_start"):
            from contextlib import closing

            with closing(
                http.client.HTTPConnection("127.0.0.1", server.server_port)
            ) as conn:
                conn.request(
                    "POST",
                    "/api/decision",
                    json.dumps({"key": self.key, "choice": choice}),
                    headers={
                        "Origin": origin,
                        "Content-Type": "application/json",
                        "X-Lab-Token": token,
                    },
                )
                return conn.getresponse().status

        here = f"http://127.0.0.1:{server.server_port}"
        with patch.object(funding, "action") as decide:
            self.assertEqual(post("http://example.org", monitor.TOKEN), 403)
            self.assertEqual(post(here, ""), 403)
            for choice in ("approved", "start"):
                self.assertEqual(post(here, monitor.TOKEN, choice), 409)
            decide.assert_not_called()
            self.assertEqual(post(here, monitor.TOKEN), 204)
            decide.assert_called_once_with(self.key, "approved")
