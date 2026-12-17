"""A connected 3-CNF obstruction to highest-frequency splitting with exact reuse."""

import unittest
from collections import Counter
from itertools import product

from lab.sat import canonical, restrict, variables
from tools.three_sat import decide, parity


def obstruction(n):
    """Place the unsatisfiable core first in the variable order."""
    if n < 1:
        raise ValueError("expected a positive number of groups")
    z, u, v = 1, 2, 3
    clauses = [(a * z, b * u, c * v) for a, b, c in product((-1, 1), repeat=3)]
    previous = z
    for i in range(n):
        x = 4 + i
        p = 4 + n + 7 * i
        for j in range(3):
            clauses.extend(parity(x, p + 2 * j, p + 2 * j + 1))
        r = p + 6
        clauses.extend([(previous, p, r), (-previous, -p, -r)])
        previous = p + 2
    return canonical(clauses)


class FrequencyObstruction(unittest.TestCase):
    def test_full_prefix_tree(self):
        n = 8
        formula = obstruction(n)
        self.assertEqual(variables(formula), list(range(1, 8 * n + 4)))
        self.assertEqual(len(formula), 14 * n + 8)
        self.assertTrue(all(len(c) == 3 for c in formula))
        signed = {v for clause in formula for v in clause}
        self.assertEqual(signed, {-v for v in signed})

        # Independent of the solver's bitset representation and cache.
        level = {formula}
        for depth in range(n + 2):
            self.assertEqual(len(level), 2**depth)
            children = set()
            for rest in level:
                self.assertTrue(all(len(c) >= 2 for c in rest))
                counts = Counter(abs(v) for c in rest for v in c)
                x = min(counts, key=lambda v: (-counts[v], v))
                if depth < n:
                    self.assertEqual((x, counts[x]), (4 + depth, 12))
                else:
                    expected = (1, 10) if depth == n else (2, 4)
                    self.assertEqual((x, counts[x]), expected)
                for literal in (-x, x):
                    child = restrict(rest, literal)
                    if depth == n + 1:
                        self.assertIn((3,), child)
                        self.assertIn((-3,), child)
                    else:
                        children.add(child)
            level = children

    def test_actual_solver(self):
        for n in range(1, 9):
            with self.subTest(n=n):
                f = obstruction(n)
                self.assertEqual(
                    decide(f, reuse=True, frequent=True),
                    dict(sat=False, splits=2 ** (n + 2) - 1, hits=0),
                )
                self.assertEqual(decide(f, reuse=True)["splits"], 3)
