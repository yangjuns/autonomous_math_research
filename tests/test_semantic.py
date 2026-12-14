import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import evaluation, formal, pilot, verifier, workflow
from lab.providers import Provider
from lab.store import Store, digest, encode


class SemanticTrial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.s = Store(self.folder / "lab")
        self.addCleanup(self.s.db.close)
        self.provider = Provider("local", "test", 64, port=12345)
        cases = [
            ("ok", "Truth holds", "True", "True.intro"),
            ("assumption", "Falsehood holds", "False → False", "fun h => h"),
            ("term", "Truth holds", "True", "False.elim"),
            ("axiom", "Truth holds", "True", "sorryAx True true"),
        ]
        self.packet, self.key = evaluation.freeze(
            [
                {
                    "suite": "formal",
                    "valid": reason == "ok",
                    "reason": reason,
                    "submission": {"claim": claim, "lean": lean, "term": term},
                }
                for reason, claim, lean, term in cases
            ]
        )
        self.commitment = digest(encode([self.packet, self.key]))
        (self.folder / "key.json").write_bytes(encode(self.key))
        (self.folder / "packet.json").write_bytes(encode(self.packet))

    def plan(self):
        return verifier.plan(self.packet, self.provider, self.commitment, semantic=True)

    def run_review(self):
        def respond(payload, key):
            data = json.loads(payload["messages"][1]["content"])
            self.assertEqual(set(data), {"claim", "lean"})
            mismatch = data["lean"] == "False → False"
            value = {
                "explanation": "Extra premise." if mismatch else "True asserts truth.",
                "decision": "reject" if mismatch else "accept",
                "fault": "assumption" if mismatch else None,
            }
            return {
                "model": "test",
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "total_tokens": 25,
                },
                "choices": [
                    {"message": {"content": json.dumps(value)}, "finish_reason": "stop"}
                ],
            }

        with patch.object(Provider, "post", side_effect=respond) as post:
            trial = verifier.review(
                self.s, self.packet, self.provider, self.commitment, semantic=True
            )
            self.assertEqual(post.call_count, 4)
        return trial

    def test_blind_dual_gate(self):
        plan = self.plan()
        trial = self.run_review()
        self.assertEqual(trial, digest(encode(plan)))
        self.assertNotIn("sorryAx", str(plan))
        summary, path = evaluation.assess(self.s, self.folder, trial, self.commitment)
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["semantic"]["valid"]["total"], 3)
        self.assertEqual(summary["proofs"]["valid"]["total"], 2)
        self.assertEqual(summary["formal"]["valid"]["total"], 1)
        self.assertEqual(summary["formal"]["flawed"]["false_acceptances"], 0)
        report = json.loads(path.read_text())
        for item in report["cases"].values():
            if item["expected"]["reason"] in ("term", "axiom"):
                self.assertEqual(item["semantic_verdict"]["decision"], "accept")
                self.assertEqual(item["received"]["fault"], item["expected"]["reason"])
        pilot.report(self.s)
        self.assertIn(
            "Combined · false accepts 0/3", (self.s.root / "note.md").read_text()
        )
        self.assertEqual(workflow.tick(self.s, True)["verifier"], summary)
        self.assertNotIn("cases", summary)
        self.assertEqual(self.s.sql("SELECT count(*) FROM claims").fetchone()[0], 0)
        with (
            patch.object(verifier, "SEMANTIC", "new policy"),
            self.assertRaises(ValueError),
        ):
            evaluation.assess(self.s, self.folder, trial, self.commitment)

    def test_binding_and_protocol_separation(self):
        original = self.plan()
        self.assertNotEqual(
            original, verifier.plan(self.packet, self.provider, self.commitment)
        )
        self.packet[0]["submission"]["term"] = "changed"
        changed = self.plan()
        self.assertEqual(original["requests"], changed["requests"])
        self.assertNotEqual(original["packet"], changed["packet"])
        self.packet[0].update(
            suite="written", submission={"claim": "test", "steps": ["a"]}
        )
        with self.assertRaises(ValueError):
            self.plan()

    def test_indeterminate_checks_block_pass(self):
        trial = self.run_review()
        with patch.object(
            formal, "verify", side_effect=subprocess.TimeoutExpired("lean", 30)
        ):
            report, _ = evaluation.assess(self.s, self.folder, trial, self.commitment)
        self.assertFalse(report["passed"])
        self.assertEqual(report["proofs"]["flawed"]["timeout"], 2)
        self.assertEqual(report["formal"]["valid"]["timeout"], 1)
        with patch.object(formal, "verify", return_value={}):
            report, _ = evaluation.assess(self.s, self.folder, trial, self.commitment)
        self.assertFalse(report["passed"])
        self.assertTrue(report["reviewer_passed"])
        self.assertEqual(report["formal"]["flawed"]["false_acceptances"], 2)

    def test_both_layers_required(self):
        self.assertEqual(
            verifier.combine(
                {"decision": "reject", "fault": "definition"}, {"accepted": True}
            )["decision"],
            "reject",
        )
        self.assertEqual(
            verifier.combine(
                {"decision": "missing"}, {"accepted": False, "fault": "term"}
            )["decision"],
            "missing",
        )
        trial = self.s.put(self.plan())
        report, _ = evaluation.assess(self.s, self.folder, trial, self.commitment)
        self.assertFalse(report["passed"])
        self.assertEqual(report["semantic"]["valid"]["missing"], 3)
        self.assertEqual(report["formal"]["flawed"]["missing"], 3)

    def test_gemini_inclusive_accounting(self):
        provider = Provider(
            "gemini",
            "test",
            30,
            input_limit=100,
            output_limit=60,
            input_nusd=2,
            output_nusd=4,
        )
        data = {
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 23}
        }
        usage = provider.usage(data)
        self.assertEqual(usage["additional_output_tokens"], 8)
        self.assertEqual(usage["output_tokens"], 13)
        self.assertEqual(usage["cost_nusd"], 72)
        with self.assertRaises(ValueError):
            self.provider.usage(data)
        data["usage"]["total_tokens"] = 14
        with self.assertRaises(ValueError):
            provider.usage(data)
