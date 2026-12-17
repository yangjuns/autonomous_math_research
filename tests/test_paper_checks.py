"""Bounded controls for the two notes. The general statements are proved in Lean."""

from itertools import combinations, combinations_with_replacement, permutations
import unittest

from tools import cyclic_matching, dense_partition, linear_matching_trial, paper_checks


class NoteControls(unittest.TestCase):
    def test_matching(self):
        self.assertEqual(cyclic_matching.small(3)[0], {3: 12})
        self.assertEqual(paper_checks.matching()["no_perfect"], 24)

    def test_relaxed_symbol_constraints(self):
        for edges, omitted in ((cyclic_matching.BASE, {"102", "203", "301"}),
                               (linear_matching_trial.EDGES, {"344", "434"})):
            cells = {e[:2]: e for e in edges}
            checked = 0
            for cols in permutations(range(len(edges) // 3)):
                chosen = [cells.get(f"{i}{j}") for i, j in enumerate(cols)]
                if None in chosen:
                    continue
                symbols = [e[2] for e in chosen if e not in omitted]
                self.assertLess(len(set(symbols)), len(symbols))
                checked += 1
            self.assertEqual(checked, 9 if len(edges) == 12 else 12)

    def test_sharpness(self):
        for k in range(6):
            weights, target = dense_partition.instance(k)
            sums = {sum(u) for n in range(len(weights)+1) for u in combinations(weights, n)}
            self.assertEqual(set(range(2*target+1)) - sums, {1, target, 2*target-1})
            self.assertEqual(dense_partition.check(k), (k+4, target, target-1))

    def test_rejection_strictly_between_half_and_target(self):
        # Repetitions and zeros are allowed by SubsetResidues.upper_bound.
        checked = 0
        for weights in combinations_with_replacement(range(9), 6):
            t, odd = divmod(sum(weights), 2)
            if odd or weights[-1] >= t:
                continue
            sums = {0}
            for a in weights:
                sums |= {s+a for s in sums}
            if t in sums:
                continue
            self.assertTrue(any(all((s-t) % d for s in sums) for d in range(t//2+1, t)))
            checked += 1
        self.assertGreater(checked, 0)
