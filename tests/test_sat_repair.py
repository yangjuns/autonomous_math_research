import tempfile
import unittest
from itertools import combinations, product
from pathlib import Path
from unittest.mock import patch

import funding
import research_tracks
from tools import sat_repair_trial as trial
from tools.sat_repair_certificate import Rewrite, Split, verify
from tools.sat_repair_check import replay


class RepairAudit(unittest.TestCase):
    def test_frozen_scope_and_no_automatic_math_credit(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(funding.subprocess, "Popen") as start:
            root = Path(folder)
            funding.prepare(root, topic=trial.TOPIC)
            offer = funding.view(root)
            self.assertEqual(offer["state"], "pending")
            self.assertEqual(offer["files"], [trial.FILE])
            self.assertEqual(offer["workers"], len(set(trial.QUESTIONS)))
            self.assertLessEqual(offer["workers"] * offer["reservation"], offer["cap"])
            self.assertEqual(offer["cap"], 37_750_000_000)
            self.assertFalse(trial.review(0, {"text": "proved"})["passed"])
            start.assert_not_called()

    def test_small_critical_transitions(self):
        reports = research_tracks.CHECKS["direct-sat"]()
        self.assertEqual([row["solutions"] for row in reports], [4, 8, 16])
        self.assertEqual([row["minimum_forced_prefixes"] for row in reports],
                         [[2, 1], [4, 2, 1], [8, 4, 2, 1]])
        self.assertEqual(sum(sum(row["transitions"]) for row in reports), 2231)
        with self.assertRaises(ValueError):
            replay(6)

    def test_nontrivial_flip_and_conditional_rewrite(self):
        formula = [(1, 2), (-1, -2)]
        for tree in [Rewrite("0", (-2,)), Split(2, Rewrite("0", (True,)), None)]:
            self.assertTrue(verify(formula, [1, 2], [
                {"0": "keep", "1": tree}, {"00": None, "01": "keep"}
            ]))
        for invalid in [None, Rewrite("0", (2,)), Rewrite("0", (1,)), Rewrite("1", (-2,)),
                        Rewrite("0", (False,)), Split(1, None, None), Split(2, None, None)]:
            with self.assertRaises(ValueError):
                verify(formula, [1, 2], [{"0": "keep", "1": invalid}, {"00": None, "01": "keep"}])

    def test_empty_formula_and_contradiction(self):
        self.assertTrue(verify([], [], []))
        self.assertFalse(verify([()], [], []))
        self.assertFalse(verify([(1,), (-1,)], [1], [{"0": None, "1": None}]))
        with self.assertRaises(ValueError):
            verify([(1,)], [1], [{"0": "keep"}])

    def test_reject_ill_typed_certificates(self):
        for invalid in [Rewrite([], ()), Rewrite("1", None), Rewrite("1", {})]:
            with self.assertRaises(ValueError):
                verify([(1,)], [1], [{"0": invalid, "1": "keep"}])
        with self.assertRaises(ValueError):
            verify([(1,)], {1}, [{"0": "keep", "1": "keep"}])

    def test_accepted_pruning_agrees_with_independent_truth_table(self):
        pool = [(1,), (-1,), (2,), (-2,), (1, 2), (1, -2), (-1, 2), (-1, -2)]
        cases = accepted = 0
        for size in range(1, len(pool)+1):
            for formula in combinations(pool, size):
                if {abs(x) for c in formula for x in c} != {1, 2}:
                    continue
                expected = any(all(any(bits[abs(v)-1] == (v > 0) for v in clause)
                                   for clause in formula) for bits in product((False, True), repeat=2))
                for output in (2, -2, False, True):
                    cases += 1
                    try:
                        answer = verify(formula, [1, 2], [
                            {"0": "keep", "1": Rewrite("0", (output,))},
                            {"00": "keep", "01": "keep"},
                        ])
                    except ValueError:
                        continue
                    accepted += 1
                    self.assertEqual(answer, expected)
        self.assertEqual(cases, 996)
        self.assertTrue(0 < accepted < cases)
