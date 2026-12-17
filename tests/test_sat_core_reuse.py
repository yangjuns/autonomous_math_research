"""Replay an unsatisfiable core on different residuals, plus SAT controls."""

import unittest
from itertools import product

from lab.sat import restrict
from tests.test_frequency_obstruction import obstruction
from tools.sat_core_reuse import refutation, solve
from tools.three_sat import decide


class CoreReuse(unittest.TestCase):
    def replay(self, formula, proof):
        derived = set()
        for clause, pivot in proof:
            if pivot == 0:
                self.assertIn(clause, formula)
            else:
                self.assertNotIn(pivot, map(abs, clause))
                for sign in (-pivot, pivot):
                    self.assertIn(tuple(sorted((*clause, sign))), derived)
            derived.add(clause)
        self.assertEqual(proof[-1][0], ())

    def test_one_certificate_for_all_prefixes(self):
        n = 8
        formula = obstruction(n)
        result = solve(formula)
        self.assertFalse(result["sat"])
        self.assertEqual(result["splits"], 0)
        proof = result["proof"]
        self.replay(formula, proof)
        self.assertEqual(len(proof), 15)
        self.assertEqual(sum(p == 0 for c, p in proof), 8)
        residuals = {formula}
        for x in range(4, 4 + n):
            residuals = {restrict(f, sign) for f in residuals for sign in (-x, x)}
        self.assertEqual(len(residuals), 2**n)
        for f in residuals:
            self.replay(f, proof)

    def test_deleting_any_core_clause(self):
        n = 8
        formula = obstruction(n)
        for missing in product((-1, 1), (-2, 2), (-3, 3)):
            with self.subTest(missing=missing):
                f = tuple(c for c in formula if c != tuple(sorted(missing)))
                # Falsify the omitted clause. Set x,p,q false and r true.
                witness = {-v for v in missing}
                witness.update(range(-4, -(8 * n + 4), -1))
                for r in range(10 + n, 8 * n + 4, 7):
                    witness.remove(-r)
                    witness.add(r)
                self.assertTrue(all(witness.intersection(c) for c in f))
                result = solve(f)
                self.assertIsNone(result["proof"])
                self.assertTrue(result["sat"])

    def test_inconclusive_unsat_and_boundaries(self):
        # An inconsistent parity cycle has no two input clauses differing
        # in just one sign. The fallback must still detect the contradiction.
        f = [(-1, 2), (1, -2), (-2, 3), (2, -3), (1, 3), (-1, -3)]
        self.assertIsNone(refutation(f))
        self.assertEqual(solve(f), dict(**decide(f, frequent=True), proof=None))
        self.assertFalse(solve(f)["sat"])
        self.assertTrue(solve([])["sat"])
        self.replay([()], refutation([()]))
        with self.assertRaises(ValueError):
            solve([(1, 2, 3, 4), ()])
