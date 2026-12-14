import unittest
from itertools import product

from lab import replay, sat


def family(k):
    return [
        [x, y, 3 * i + 3, 3 * i + 4, 3 * i + 5]
        for i, (x, y) in enumerate(list(product((1, -1), (2, -2))) * k)
    ]


WITNESS = [[1, 2, 3, 4], [-1, 5, 6, 7]]


class SAT(unittest.TestCase):
    def test_fixtures(self):
        for i, (f, h, b) in enumerate(
            [
                ([[1, 2, 3]], 1, 1),
                (WITNESS, 2, 3),
                (family(1), 3, 6),
                (family(2), 4, 10),
                (family(3), 5, 14),
            ]
        ):
            self.assertEqual(sat.adaptive(f)[0], h)
            self.assertEqual(len(sat.coverage(f)), b)
            if i < 3:
                self.assertEqual(len(sat.fixed(f)), b)

    def test_rules(self):
        for f in ([[0]], [[1, 1]], [[-1, 1]], [[True]]):
            with self.assertRaises(ValueError):
                sat.canonical(f)
        self.assertEqual(sat.restrict(((1,),), -1), ((),))
        for f, cost in [
            ([], 0),
            ([[], [1], [-1], [1, 2, 3]], 1),
            ([[1, 2, 3], [4, 5, 6]], 2),
            ([[1, 2, 3, 4, 5]], 3),
        ]:
            self.assertEqual(sat.adaptive(f)[0], cost)
            self.assertEqual(len(sat.fixed(f)), cost)

    def test_replay(self):
        h, tree = sat.adaptive(WITNESS)
        replay.check(WITNESS, tree, h)
        for bad, bound in (
            (tree, 1),
            (tree, 3),
            (None, h),
            ([1, [1, None, None], None], h),
        ):
            with self.assertRaises(ValueError):
                replay.check(WITNESS, bad, bound)
