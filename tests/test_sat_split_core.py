"""An exponential family with at most two sign patterns per variable triple."""

import unittest
from collections import Counter
from itertools import product

from lab.sat import canonical, variables
from tools.three_sat import decide


def split_core(n):
    core = []
    for v, (z, u) in enumerate(product((1, -1), (2, -2)), start=3):
        core.extend([(z, u, v), (z, u, -v)])
    clauses = list(core)
    previous = 1
    for i in range(n):
        x = 7 + i
        p = 7 + n + 13 * i
        for j in range(6):
            a = p + 2 * j
            clauses.extend([(x, a, a + 1), (-x, -a, -a - 1)])
        r = p + 12
        clauses.extend([(previous, p, r), (-previous, -p, -r)])
        previous = p + 2
    return canonical(core), canonical(clauses)


class SplitCore(unittest.TestCase):
    def test_shape_and_decision(self):
        for n in range(1, 9):
            with self.subTest(n=n):
                _, f = split_core(n)
                self.assertEqual(len(f), 14 * n + 8)
                self.assertEqual(variables(f), list(range(1, 14 * n + 7)))
                signs = {v for c in f for v in c}
                self.assertEqual(signs, {-v for v in signs})
                triples = Counter(frozenset(map(abs, c)) for c in f)
                self.assertTrue(all(len(t) == 3 for t in triples))
                self.assertEqual(set(triples.values()), {2})
                reached = {1}
                while True:
                    size = len(reached)
                    for t in triples:
                        if reached & t:
                            reached.update(t)
                    if len(reached) == size:
                        break
                self.assertEqual(reached, set(variables(f)))
                self.assertEqual(
                    decide(f, frequent=True, reuse=True),
                    dict(sat=False, splits=2 ** (n + 2) - 1, hits=0),
                )
                self.assertEqual(decide(f, frequent=False)["splits"], 3)

    def test_delete_any_core_clause(self):
        n = 6
        core, f = split_core(n)
        # Enumerate all 64 core assignments independently of the solver.
        violations = []
        for values in product((1, -1), repeat=6):
            true = {v * s for v, s in enumerate(values, start=1)}
            bad = [c for c in core if true.isdisjoint(c)]
            self.assertEqual(len(bad), 1)
            violations.append(bad[0])
        self.assertEqual(Counter(violations), Counter({c: 8 for c in core}))
        for removed in core:
            rest = [c for c in f if c != removed]
            # Falsify exactly the removed clause. All x and p are false,
            # all q and r true. Unused core auxiliaries are false.
            positive = {-v for v in removed if v < 0}
            for i in range(n):
                p = 7 + n + 13 * i
                positive.update(range(p + 1, p + 12, 2))
                positive.add(p + 12)
            for c in rest:
                self.assertTrue(any((abs(v) in positive) == (v > 0) for v in c))
            self.assertTrue(decide(rest, frequent=True)["sat"])
