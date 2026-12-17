import json
import unittest
from unittest.mock import patch

from tools import branch_policy as policy


def response(raw):
    obj = {"result": json.dumps(raw), "argument": "choice", "gap": "limited"}
    return {"text": json.dumps(obj)}


class BranchPolicyTests(unittest.TestCase):
    def test_frozen_controls_and_reference_decisions(self):
        self.assertEqual(len(set(policy.QUESTIONS)), 4)
        for question in policy.QUESTIONS:
            self.assertIn("result 是八个权重的 JSON 数组字符串", question)
        self.assertEqual(policy.check(), {
            "first": [553, 607, 572], "frequent": [368, 232, 500],
            "binary": [276, 173, 194], "balanced": [317, 236, 727],
            "product": [245, 168, 227], "tuned": [178, 141, 179],
        })
        baseline = policy.review(0, response(policy.CONTROLS["tuned"]))
        self.assertEqual(baseline["value"], 498)
        self.assertFalse(baseline["passed"])

    def test_invalid_data_never_scored(self):
        with patch.object(policy, "evaluate") as score:
            for raw in ([], [0] * 9, [True] * 8, [1.0] * 8, [-101] * 8,
                        [101] * 8, "run()", {}, None):
                self.assertFalse(policy.review(0, response(raw))["passed"])
            for text in ("", "[]", '{"result":"[]"}', "{" * 70000,
                         '{"result":"[0,0,0,0,0,0,0,0]","argument":"a","gap":"b","x":1}'):
                self.assertFalse(policy.review(1, {"text": text})["passed"])
            for i in (True, -1, 4):
                self.assertFalse(policy.review(i, response([1] * 8))["passed"])
            score.assert_not_called()

    def test_thresholds_and_limit(self):
        with self.assertRaises(OverflowError):
            policy.solve([(1, 2, 3)], policy.CONTROLS["first"], limit=0)
        answer = response([100, -100] + [0] * 6)
        for groups, passed in (([170, 141, 162], True), ([171, 141, 162], False),
                               ([160, 156, 150], False), ([196, 110, 150], False),
                               ([150, 120, 197], False)):
            with patch.object(policy, "evaluate", return_value=groups):
                result = policy.review(3, answer)
                self.assertEqual(result["passed"], passed)
                self.assertEqual(result["improved"], passed)
        for error in (ValueError("wrong verdict"), OverflowError("limit")):
            with patch.object(policy, "evaluate", side_effect=error):
                self.assertFalse(policy.review(2, answer)["passed"])
