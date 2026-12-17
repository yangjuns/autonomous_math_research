"""Width-four closure and a width-five elimination proof on a 3 by 3 array."""

import unittest
from collections import Counter
from itertools import product

from tools.branch_experiments import _refute


LINES = [(1, 2, 3), (4, 5, 6), (7, 8, 9),
         (1, 4, 7), (2, 5, 8), (3, 6, 9)]
ORDER = (1, 5, 9, 2, 4, 3, 6, 7, 8)


def formula(odd):
    clauses = set()
    for i, line in enumerate(LINES):
        for signs in product((-1, 1), repeat=3):
            if signs.count(-1) % 2 != (odd and i == 0):
                clauses.add(frozenset(x * s for x, s in zip(line, signs, strict=True)))
    return clauses


def resolve(clauses, pivot):
    left = [c - {pivot} for c in clauses if pivot in c]
    right = [c - {-pivot} for c in clauses if -pivot in c]
    for a in left:
        for b in right:
            if all(-literal not in a for literal in b):
                yield a | b


def closure(clauses, width):
    known = clauses.copy()
    while True:
        previous = len(known)
        for pivot in ORDER:
            known.update(c for c in resolve(known, pivot) if len(c) <= width)
        if previous == len(known):
            return known


class ResolutionLimit(unittest.TestCase):
    def test_width_gap(self):
        for odd, expected in ((True, 0), (False, 16)):
            with self.subTest(odd=odd):
                clauses = formula(odd)
                self.assertEqual(len(clauses), 24)
                count = 0
                for bits in product(range(2), repeat=9):
                    model = all(any(bits[abs(x) - 1] == (x > 0) for x in c)
                                for c in clauses)
                    direct = all(sum(bits[x - 1] for x in line) % 2 == (odd and i == 0)
                                 for i, line in enumerate(LINES))
                    self.assertEqual(model, direct)
                    count += model
                self.assertEqual(count, expected)
                bounded = closure(clauses, 4)
                self.assertEqual(Counter(map(len, bounded)), {3: 24, 4: 360})
                self.assertFalse(_refute(clauses, 4))

                # Eliminate one variable at a time, retaining all resolvents.
                peak = 3
                for pivot in ORDER:
                    added = set(resolve(clauses, pivot))
                    peak = max(peak, max(map(len, added), default=0))
                    clauses = {c for c in clauses if pivot not in c and -pivot not in c}
                    clauses.update(added)
                self.assertEqual(peak, 5)
                self.assertEqual(clauses, {frozenset()} if odd else set())
