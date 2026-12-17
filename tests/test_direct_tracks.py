"""Independent truth tables and SAT checks for the direct investigations."""

import json
import unittest
from itertools import combinations, product

from lab.sat import variables
from tools import circuit_search as circuit
from tools import three_sat as sat
from tools import track_checks


def brute(clauses):
    vs = variables(clauses)
    for signs in product((-1, 1), repeat=len(vs)):
        true = {v * s for v, s in zip(vs, signs)}
        if all(true.intersection(c) for c in clauses):
            return True
    return False


class DirectTracks(unittest.TestCase):
    def test_ordered_sat(self):
        candidates = [(x, y, z) for x, y, z in product((1, -1), (2, -2), (3, -3))]
        for size in range(9):
            for f in combinations(candidates, size):
                for reuse in (False, True):
                    self.assertEqual(sat.decide(f, reuse)["sat"], brute(f))
        for n in (2, 3, 4):
            for f in (sat.chains(n, False), sat.chains(n), sat.distinct(n)):
                self.assertEqual(sat.decide(f)["sat"], brute(f))

    def test_series(self):
        for n in (4, 6, 8, 10, 12):
            r = sat.experiment(n)
            self.assertTrue(r["control"]["sat"])
            self.assertFalse(any(r[k]["sat"] for k in ("plain", "memo", "distinct")))
            self.assertEqual(r["plain"]["splits"], 2 ** (n - 1) - 1)
            self.assertEqual(r["memo"]["splits"], 2 * n - 3)
            self.assertGreaterEqual(r["distinct"]["splits"], 2**n)
            self.assertGreater(r["memo"]["hits"], 0)

    def test_circuit_costs(self):
        small = circuit.experiment(False)
        full = circuit.experiment(True)
        self.assertEqual(small["histogram"], [8, 24, 64, 30, 104, 8, 18])
        self.assertEqual(full["histogram"], [8, 30, 114, 80, 24])
        parity = sum((i.bit_count() % 2) << i for i in range(8))
        self.assertEqual((small["costs"][parity], full["costs"][parity]), (6, 2))
        for t in range(256):
            self.assertLessEqual(full["costs"][t], small["costs"][t])
            self.assertEqual(full["costs"][t], full["costs"][255 - t])
        # Every possible truth table on two signals is included.
        for a, b in combinations(circuit.INPUTS, 2):
            for op in range(16):
                table = sum(
                    ((op >> (2 * (a >> i & 1) + (b >> i & 1))) & 1) << i
                    for i in range(8)
                )
                self.assertLessEqual(full["costs"][table], 1)


class CheckWitnesses(unittest.TestCase):
    def test_circuit(self):
        gates = [
            ["xor", 1, 2],
            ["xor", 3, 4],
            ["xor", 1, 3],
            ["or", 5, 6],
            ["or", 7, 8],
            ["xor", 5, 6],
            ["and", 9, -10],
        ]
        answer = {"text": json.dumps({"result": json.dumps(gates)})}
        self.assertTrue(track_checks.review(2, answer)["passed"])
        self.assertFalse(track_checks.exact_two(gates[:-1])["passed"])

    def test_sat(self):
        clauses = [[a, b, c] for a, b, c in product((6, -6), (7, -7), (8, -8))]
        for x in range(1, 6):
            clauses.extend(map(list, sat.parity(x, 6, 7)))
        self.assertEqual(track_checks.hard_sat(clauses, False)["splits"], 15)
        self.assertEqual(track_checks.hard_sat(clauses, True)["splits"], 3)
        self.assertEqual(
            track_checks.hard_sat(clauses[1:], True)["reason"], "satisfiable"
        )

    def test_centers(self):
        # Four centers, one in each guard for eight of the ten coordinate pairs.
        rows = [
            0,
            14,
            21,
            27,
            0,
            14,
            27,
            21,
            0,
            14,
            21,
            27,
            -1,
            -1,
            -1,
            -1,
            0,
            21,
            27,
            14,
            -1,
            -1,
            -1,
            -1,
            0,
            21,
            14,
            27,
            0,
            27,
            21,
            14,
            0,
            27,
            14,
            21,
            0,
            21,
            14,
            27,
        ]
        self.assertTrue(track_checks.centers(rows)["passed"])
        rows[0] = 4
        self.assertFalse(track_checks.centers(rows)["passed"])

    def test_malformed(self):
        for i in range(4):
            for x in (None, "[true]", "not JSON", "[[1, 1, 2]]", "[]", "[[1]]"):
                answer = {"text": json.dumps({"result": x})}
                self.assertFalse(track_checks.review(i, answer)["passed"])
