"""Independent local controls for the self-contained VM tool."""

import json
import unittest

from tools import branch_policy, branch_replay, three_sat, vm_strategy as vm


class VMStrategyTest(unittest.TestCase):
    def test_shards_and_existing_controls(self):
        unique = set()
        for index in range(10):
            cases, report = vm._experiment(index)
            for i, clauses in enumerate(cases):
                signature = frozenset(map(frozenset, clauses))
                self.assertNotIn(signature, unique)
                unique.add(signature)
                self.assertEqual(report["sat"][i], three_sat.decide(clauses, frequent=True)["sat"])
                if index in (0, 9):
                    for key, policy in (("base", "product"), ("tuned", "tuned")):
                        self.assertEqual(
                            (report["sat"][i], report[key][i]),
                            branch_policy.solve(clauses, branch_policy.CONTROLS[policy]),
                        )
        self.assertEqual(vm._trap(6, 0), branch_replay.trap(6))

    def test_feedback_and_bounded_retry(self):
        prompts = []
        answers = iter(['{"action":1}', '{"action":1}', '{"action": 11}'])

        def choose(prompt):
            prompts.append(prompt)
            return next(answers)

        result = vm.run_agent(0, choose)
        self.assertEqual(len(prompts), 3)
        self.assertIn(json.dumps(result["trials"][0], separators=(",", ":")), prompts[1])
        self.assertEqual([trial["action"] for trial in result["trials"]], [1, 11])
        self.assertEqual(result["base"][:2], [6, 6])
        self.assertEqual(result["tuned"][:2], [49, 193])
        self.assertLess(len(json.dumps(result).encode()), 1800)
        self.assertTrue(vm.verify_agent(0, result))
        self.assertFalse(vm.verify_agent(1, result))
        for field, value in (("sat", [int(v) for v in result["sat"]]),
                             ("trials", result["trials"][:1]), ("extra", 1)):
            self.assertFalse(vm.verify_agent(0, dict(result, **{field: value})))
        result["trials"][1]["splits"][0] += 1
        self.assertFalse(vm.verify_agent(0, result))

    def test_invalid_model_actions_fail_closed(self):
        for answer in ('', '{"action":12}', '{"action":true}', '{"action":1,"action":2}',
                       '{"action":4}', '{"action":2,"exec":"bad"}', '1' * 513):
            with self.assertRaises(ValueError):
                vm.run_agent(0, lambda _: answer)
        for bad_index in (-1, 10, True):
            with self.assertRaises(ValueError):
                vm.run_agent(bad_index, lambda _: self.fail("invalid shard reached model"))
        self.assertFalse(vm.verify_agent(0, {}))
