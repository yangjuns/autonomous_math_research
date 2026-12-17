import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import funding
from tools import branch_policy


class PolicyFundingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "funding"
        self.key = funding.prepare(self.root, policy=True)
        self.folder, self.plan = funding.load(self.root, self.key)

    def test_scope_and_budget(self):
        offer = funding.view(self.root)
        self.assertEqual(offer["state"], "pending")
        self.assertEqual(offer["questions"], list(branch_policy.QUESTIONS))
        self.assertEqual(len(set(offer["questions"])), 4)
        self.assertEqual(offer["workers"], 4)
        self.assertEqual(offer["cap"], 18_880_000_000)
        self.assertEqual(offer["estimate"], [280_000_000, 1_350_000_000])
        self.assertLessEqual(4 * offer["reservation"], offer["cap"])
        self.assertEqual(offer["files"], ["BRANCH_POLICY.md"])
        self.assertIn("BRANCH_POLICY.md", funding.PROPOSAL_FILES)
        self.assertEqual(offer["goal"], self.plan["goal"])
        for term in (
            "本机测试集", "外部模型看不到测试样例", "498 次", "473 次",
            "至少减少 25 次", "5%", "未达标不续跑", "不能推出",
        ):
            self.assertIn(term, offer["goal"])
        self.assertNotIn("盲测", offer["goal"])
        self.assertFalse((self.folder / "trial").exists())
        with self.assertRaises(ValueError):
            funding.prepare(self.root, scale=True, policy=True)
        with self.assertRaises(ValueError):
            funding.prepare(self.root)

    def test_requires_current_checker_and_explicit_approval(self):
        with patch.object(funding.subprocess, "Popen") as launch:
            funding.recover_start(self.root)
            with patch.object(branch_policy, "__file__", __file__):
                self.assertEqual(funding.view(self.root)["state"], "stale")
                with self.assertRaises(ValueError):
                    funding.action(self.key, "approved", self.root)
            funding.action(self.key, "declined", self.root)
            with self.assertRaises(ValueError):
                funding.action(self.key, "approved", self.root)
            funding.recover_start(self.root)
            launch.assert_not_called()

    def test_single_use_dispatch_only_sends_frozen_notes_and_one_question(self):
        def answer(body, credential):
            self.assertEqual(credential, "mock")
            self.assertEqual(body["max_tokens"], 16384)
            return {
                "model": body["model"],
                "usage": {"prompt_tokens": 500, "completion_tokens": 100, "total_tokens": 600},
                "choices": [{
                    "finish_reason": "stop",
                    "message": {"content": json.dumps({
                        "result": "[]", "argument": "invalid", "gap": "test"
                    })},
                }],
            }

        with (
            patch.object(funding.subprocess, "Popen") as launch,
            patch.object(funding.Provider, "credential", return_value="mock"),
            patch.object(funding.Provider, "post", side_effect=answer) as post,
            patch.object(branch_policy, "review", wraps=branch_policy.review) as review,
        ):
            funding.action(self.key, "approved", self.root)
            launch.assert_called_once()
            with self.assertRaises(ValueError):
                funding.action(self.key, "approved", self.root)
            funding.execute(self.key, self.root)
            with self.assertRaises(PermissionError):
                funding.execute(self.key, self.root)
            self.assertEqual(post.call_count, 4)
            self.assertEqual([c.args[0] for c in review.call_args_list], list(range(4)))
            submissions = [
                json.loads(c.args[0]["messages"][1]["content"]) for c in post.call_args_list
            ]
            self.assertCountEqual(submissions, [
                {"question": q, "notes": self.plan["files"]["BRANCH_POLICY.md"]}
                for q in branch_policy.QUESTIONS
            ])
        result = funding.view(self.root)
        self.assertEqual(result["state"], "finished")
        self.assertEqual(result["verified"], 0)
        self.assertEqual(result["spent"], 16_000_000)
        self.assertEqual(result["held"], 0)
        self.assertEqual(funding.read(self.folder / "trial/budget.json"), {})
