import unittest
from itertools import combinations
from math import lcm

from tools.subset_moduli_trial import certificate, experiment, instance, witness


class ModuliTrial(unittest.TestCase):
    def test_first_failure(self):
        for k in range(1, 10):
            weights, target = instance(k)
            self.assertEqual(len(set(weights)), k + 3)
            self.assertTrue(all(0 < w < target for w in weights))
            self.assertEqual(sum(weights), 2 * target)
            sums = {0}
            for w in weights:
                sums |= {s + w for s in sums}
            self.assertNotIn(target, sums)
            self.assertIn(target + 1, sums)
            for m in range(1, 3 * 2**k + 1):
                self.assertIn(target - m, sums)
            self.assertFalse(any((s - target) % (3 * 2**k + 1) == 0 for s in sums))

    def test_joint_witness(self):
        weights, target = instance(12)
        for group in combinations(range(2, 24), 3):
            subset = witness(12, group)
            self.assertTrue(set(subset) <= set(weights))
            self.assertEqual(len(set(subset)), len(subset))
            self.assertTrue(all((target - sum(subset)) % m == 0 for m in group))
        with self.assertRaises(ValueError):
            witness(12, [3 * 2**12 + 1])
        with self.assertRaises(ValueError):
            certificate(7)

    def test_size_bounds(self):
        for row in experiment():
            k = row["k"]
            lo, hi = row["rejecting_group"]
            self.assertTrue(2 <= lo <= hi == k**2)
            self.assertLessEqual(hi ** row["all_groups_through_size"], 3 * 2**k)
            self.assertGreater(lcm(*range(lo, hi + 1)), 5 * 2**k + 1)
            self.assertEqual(row["rejecting_lcm"], lcm(*range(lo, hi + 1)))
            self.assertLessEqual(lcm(*range(lo + 1, hi + 1)), row["target"])


if __name__ == "__main__":
    unittest.main()
