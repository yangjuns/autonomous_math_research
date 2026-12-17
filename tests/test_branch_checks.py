"""Private offline controls and input boundaries for the four new trials."""

import json
import tempfile
import unittest
from itertools import product
from pathlib import Path

import funding
from tools.branch_checks import review


def check(i, data):
    return review(i, {"text": json.dumps({"result": json.dumps(data)})})


class BranchChecks(unittest.TestCase):
    def test_parity_core(self):
        # Grid rows have even parity. Only the first column has odd parity.
        triples = [[3 * i + j + 1 for j in range(3)] for i in range(3)]
        triples += [list(col) for col in zip(*triples)]
        clauses = [
            [v * s for v, s in zip(triple, signs)]
            for i, triple in enumerate(triples)
            for signs in product((-1, 1), repeat=3)
            if signs.count(-1) % 2 != int(i == 3)
        ]
        self.assertEqual(
            check(0, clauses), {"passed": True, "improved": False, "clauses": 24}
        )
        self.assertFalse(check(0, clauses[:-1])["passed"])
        clauses[0][0] = -clauses[0][0]
        self.assertFalse(check(0, clauses)["passed"])

    def test_odd_cycle_extension(self):
        edges = []
        for i in range(7):
            j = (i + 1) % 7
            edges.extend([[i, j], [i + 7, j], [i, j + 7], [i + 7, 14]])
        self.assertTrue(check(1, edges)["passed"])
        self.assertFalse(check(1, edges[:-1])["passed"])
        self.assertFalse(check(1, edges[:-1] + [[0, 2]])["passed"])

    def test_switched_graphs(self):
        base = [
            [0, 2],
            [0, 3],
            [1, 2],
            [1, 3],
            [5, 10],
            [8, 9],
            [5, 6],
            [4, 8],
            [5, 9],
            [4, 11],
            [8, 11],
            [7, 9],
            [6, 7],
            [6, 10],
            [4, 7],
            [4, 10],
            [5, 11],
            [8, 10],
            [7, 11],
            [6, 9],
        ]
        neighbors = [(3, 0), (3, 1), (2, 0), (1, 2), (2, 3), (3, 2), (1, 0), (1, 0)]
        pair = [
            base
            + [
                [i, j]
                for j, row in enumerate(neighbors, 4)
                for i in range(4)
                if (i in row) == keep
            ]
            for keep in (False, True)
        ]
        self.assertTrue(check(2, [12, *pair])["passed"])
        self.assertFalse(check(2, [12, pair[1], pair[1]])["passed"])
        self.assertFalse(check(2, [12, pair[0], pair[1][:-1]])["passed"])

    def test_modular_gap(self):
        numbers = [3, 7, 56, 98, 139, 167, 176, 226, 241, 249]
        result = check(3, numbers)
        self.assertTrue(result["passed"])
        self.assertEqual(result["target"], 681)
        self.assertFalse(check(3, numbers[:-1] + [True])["passed"])
        self.assertFalse(check(3, list(range(1, 10)) + [11])["passed"])

    def test_bounds_and_encoding(self):
        for i in range(4):
            for value in (
                [],
                [None],
                [True],
                [[1, 2]] * 500,
                [[1, 2, 3]] * 9,
                [7, [], []],
            ):
                self.assertFalse(check(i, value)["passed"])
            for invalid in (
                "not json",
                '{"result":[1]}',
                '{"result":"[]","result":"[]"}',
            ):
                self.assertFalse(review(i, {"text": invalid})["passed"])

    def test_estimate(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            _, plan = funding.load(root, funding.prepare(root))
            provider = funding.Provider(**plan["provider"])
            low, high = plan["estimate"]
            self.assertEqual(list(plan["files"]), ["BRANCH_TRIAL.md"])
            self.assertEqual(
                low, 4 * (500 * provider.input_nusd + 3400 * provider.output_nusd)
            )
            top = 4 * (
                2000 * provider.input_nusd + provider.max_tokens * provider.output_nusd
            )
            self.assertLessEqual(top, high)
            self.assertLess(high - top, 10_000_000)
            self.assertLessEqual(4 * provider.bound, plan["cap"])
