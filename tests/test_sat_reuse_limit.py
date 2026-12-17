"""K4 parity defeats the restricted conflict reuse experiment."""

import unittest
from itertools import product

from lab.sat import canonical, variables
from tests.test_frequency_obstruction import obstruction
from tools.sat_core_reuse import solve
from tools.three_sat import parity


# Edge order AB, AC, AD, BC, BD, CD. Only A requires odd parity.
CORE = canonical(
    parity(-1, 2, 3) + parity(1, 4, 5) + parity(2, 4, 6) + parity(3, 5, 6)
)


def instance(n):
    """Replace the original core, shifting the distractor variables by three."""
    shift = {v: v + 3 for v in range(4, 8 * n + 4)}
    shift[1] = 1
    shift.update({-v: -w for v, w in shift.items()})
    return canonical(CORE + tuple(
        tuple(shift[v] for v in c)
        for c in obstruction(n) if max(map(abs, c)) > 3
    ))


class ReuseLimit(unittest.TestCase):
    def test_no_initial_resolution_and_exponential_prefix(self):
        for n in range(1, 9):
            with self.subTest(n=n):
                f = instance(n)
                self.assertEqual(variables(f), list(range(1, 8 * n + 7)))
                self.assertEqual(len(f), 14 * n + 16)
                self.assertTrue(all(len(c) == 3 for c in f))
                signs = {x for c in f for x in c}
                self.assertEqual(signs, {-x for x in signs})
                result = solve(f)
                self.assertIsNone(result["proof"])
                self.assertFalse(result["sat"])
                self.assertGreaterEqual(result["splits"], 2 ** (n + 1) - 1)

    def test_delete_one_clause(self):
        # Every missing clause has a concrete witness, checked on the full input.
        n = 8
        f = instance(n)
        witnesses = {}
        for bits in product((-1, 1), repeat=6):
            assignment = {i * sign for i, sign in enumerate(bits, 1)}
            violated = [c for c in CORE if assignment.isdisjoint(c)]
            self.assertTrue(violated)
            if len(violated) == 1:
                witnesses[violated[0]] = assignment
        self.assertEqual(set(witnesses), set(CORE))
        for missing, core_assignment in witnesses.items():
            with self.subTest(missing=missing):
                # All x,p,q false, all r true.
                witness = core_assignment.copy()
                for v in range(7, 8 * n + 7):
                    witness.add(v if v >= 13 + n and (v - 13 - n) % 7 == 0 else -v)
                control = tuple(c for c in f if c != missing)
                self.assertTrue(all(witness.intersection(c) for c in control))
                self.assertTrue(solve(control)["sat"])
