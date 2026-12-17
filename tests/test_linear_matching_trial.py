import unittest
from itertools import combinations

from tools.linear_matching_trial import EDGES, SIGNED, check


class LinearMatchingTrial(unittest.TestCase):
    def test_independent_subset_count(self):
        result = check()
        # Unlike the permutation checker, enumerate all subsets of five edges.
        choices = [list(zip(*edges)) for edges in combinations(EDGES, 5)]
        candidates = [c for c in choices if len(set(c[0])) == len(set(c[1])) == 5]
        self.assertEqual(len(candidates), 12)
        self.assertEqual(len(result["candidates"]), len(candidates))
        self.assertFalse(any(len(set(c[2])) == 5 for c in candidates))
        self.assertEqual(result["perfect_matchings"], 0)

    def test_bad_certificates(self):
        with self.assertRaisesRegex(ValueError, "share a pair"):
            check([*EDGES[:-1], "414"])
        with self.assertRaisesRegex(ValueError, "signed sum"):
            check(signed=(0, *SIGNED[1:]))
        with self.assertRaisesRegex(ValueError, "integer"):
            check(signed=[1 / 3] * 15)

    def test_positive_control(self):
        # Three disjoint cyclic transversals in the addition table mod 5.
        edges = [f"{r}{(r+d)%5}{(2*r+d)%5}" for d in range(3) for r in range(5)]
        with self.assertRaisesRegex(ValueError, "perfect matching found"):
            check(edges, [1] * 5 + [0] * 10)
