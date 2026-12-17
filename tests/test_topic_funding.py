"""Exercise frozen topics against a temporary ledger and a mocked provider."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import funding
from tools import affine_error_review, parallel_witnesses, projection_error


SUBSET = [1, 16, 20, 29, 36, 40]
SHARED_ERROR = [[1, 0], [1, 3], [1, 5], [1, 9]]


def answer(data):
    return {"text": json.dumps({"result": json.dumps(data), "argument": "test", "gap": "unknown"})}


class TopicFunding(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "funding"
        self.launch = self.enterContext(patch.object(funding.subprocess, "Popen"))
        self.enterContext(patch.object(funding.Provider, "credential", return_value="offline"))
        self.post = self.enterContext(patch.object(funding.Provider, "post"))
        self.enterContext(patch.object(funding.budget_policy, "approve_pending",
                                       side_effect=AssertionError("unexpected production approval")))

    def test_only_one_registered_scope(self):
        for options in (dict(topic="../arbitrary"), dict(topic=""),
                        dict(topic=parallel_witnesses.TOPIC, policy=True),
                        dict(topic=parallel_witnesses.TOPIC, independent=True),
                        dict(topic=parallel_witnesses.TOPIC, scale=True)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                funding.prepare(self.root, **options)
        self.assertFalse((self.root / "current.json").exists())
        self.launch.assert_not_called()
        self.post.assert_not_called()

    def test_prior_approval_blocks_same_topic_and_partial_question_reuse(self):
        # Close two simulated batches so a check limited to current.json would fail.
        for module, state in ((parallel_witnesses, "partial"), (affine_error_review, "finished")):
            key = funding.prepare(self.root, topic=module.TOPIC)
            funding.action(key, "approved", self.root)
            path = self.root / key / "job.json"
            funding.save(path, dict(funding.read(path), state=state))

        changed = tuple("replacement " + q for q in parallel_witnesses.QUESTIONS)
        overlap = (*projection_error.QUESTIONS[:-1], parallel_witnesses.QUESTIONS[2])
        for module, questions in ((parallel_witnesses, changed), (projection_error, overlap)):
            with self.subTest(topic=module.TOPIC), patch.object(module, "QUESTIONS", questions):
                with self.assertRaisesRegex(ValueError, "previously approved"):
                    funding.prepare(self.root, topic=module.TOPIC)
                self.assertEqual(funding.view(self.root)["key"], key)
                self.assertEqual(len(list(self.root.glob("*/plan.json"))), 2)
        self.assertEqual(self.launch.call_count, 2)
        self.post.assert_not_called()

    def test_seven_distinct_requests_only_receive_their_own_input(self):
        module = parallel_witnesses
        key = funding.prepare(self.root, topic=module.TOPIC)
        plan = funding.view(self.root)
        self.assertEqual(plan["workers"], 7)
        self.assertEqual(len(set(plan["questions"])), 7)
        self.assertEqual(plan["questions"], list(module.QUESTIONS))
        self.assertEqual(plan["files"], [module.FILE])
        self.assertEqual(plan["cap"], module.CAP)
        self.assertLessEqual(plan["reservation"] * 7, module.CAP)
        self.assertIsNone(plan["expected_points"])
        self.assertEqual(plan["state"], "pending")
        self.post.assert_not_called()
        funding.action(key, "approved", self.root)
        self.launch.assert_called_once()

        # Return a well-formed answer to every question, including the proof obligations.
        self.post.return_value = {
            "model": plan["model"],
            "usage": {"prompt_tokens": 50, "completion_tokens": 20, "total_tokens": 70},
            "choices": [{"finish_reason": "stop", "message": {"content": answer(SUBSET)["text"]}}],
        }
        funding.execute(key, self.root)
        notes = (funding.BASE / "docs" / module.FILE).read_text()
        sent = []
        for call in self.post.call_args_list:
            messages = call.args[0]["messages"]
            self.assertEqual([m["role"] for m in messages], ["system", "user"])
            sent.append(json.loads(messages[1]["content"]))
        self.assertCountEqual(sent, [{"notes": notes, "question": q} for q in module.QUESTIONS])
        summary = funding.read(self.root / key / "summary.json")
        checks = summary["checks"]
        self.assertEqual([row["direction"] for row in checks], list(module.DIRECTIONS))
        self.assertEqual([row["kind"] for row in checks], ["finite"] * 5 + ["argument"] * 2)
        self.assertEqual([i for i, row in enumerate(checks) if row["passed"]], [2])
        view = funding.view(self.root)
        self.assertEqual((view["state"], view["completed"], view["verified"]), ("finished", 7, 1))
        self.assertEqual(view["held"], 0)
        self.assertTrue(0 < view["spent"] <= view["cap"])
        with self.assertRaises(PermissionError):
            funding.execute(key, self.root)
        self.assertEqual(self.post.call_count, 7)


class TopicChecks(unittest.TestCase):
    def test_finite_examples_and_invalid_edits(self):
        for module, index, valid, invalid in (
            (parallel_witnesses, 2, SUBSET, [[True, *SUBSET[1:]], [1, 1, *SUBSET[2:]], SUBSET[:-1]]),
            (projection_error, 1, SHARED_ERROR, [
                [[True, 0], *SHARED_ERROR[1:]], [[1, 3], *SHARED_ERROR[1:]],
                [[1, 16], *SHARED_ERROR[1:]], [[2, 0], *SHARED_ERROR[1:]],
            ]),
        ):
            with self.subTest(topic=module.TOPIC):
                self.assertTrue(module.review(index, answer(valid))["passed"])
                for bad in invalid:
                    self.assertFalse(module.review(index, answer(bad))["passed"])

    def test_finite_checks_fail_closed_on_malformed_responses(self):
        for module, count in ((parallel_witnesses, 5), (projection_error, 4)):
            for i in range(count):
                with self.subTest(topic=module.TOPIC, index=i):
                    for response in ({}, {"text": "not JSON"}, {"text": '{"result":[1]}'},
                                     {"text": '{"result":"[]","result":"[]"}'}, answer([])):
                        result = module.review(i, response)
                        self.assertEqual(result["kind"], "finite")
                        self.assertIs(result["passed"], False)

    def test_arguments_are_never_accepted_as_finite_witnesses(self):
        for module, first in ((parallel_witnesses, 5), (projection_error, 4),
                              (affine_error_review, 0)):
            for i in range(first, len(module.QUESTIONS)):
                with self.subTest(topic=module.TOPIC, index=i):
                    result = module.review(i, answer(SHARED_ERROR))
                    self.assertEqual(result["kind"], "argument")
                    self.assertIs(result["passed"], False)
                    self.assertTrue(result["reason"])
