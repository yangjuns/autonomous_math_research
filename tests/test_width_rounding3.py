"""Finite certificate and small independent checks for WIDTH_ROUNDING3.md."""

import unittest
from fractions import Fraction as F
from itertools import combinations, combinations_with_replacement, pairwise, product

from tools import rounding3 as r


class Rounding3Test(unittest.TestCase):
    def test_certificate(self):
        r.check_parameters()
        self.assertEqual(1 / r.T, F(199, 20))
        rows = list(r.intervals())
        self.assertEqual(len(rows), 64)
        self.assertEqual(rows[0][0], r.A)
        self.assertEqual(rows[-1][1], r.T)
        self.assertEqual({n for _, _, n, _ in rows}, set(range(2, 8)))
        self.assertGreater(min(row[3] for row in rows), F(39, 10**6))
        for previous, current in pairwise(rows):
            self.assertEqual(previous[1], current[0])

    def test_common_witness(self):
        # Flip signs so the common assignment is all ones. At most eight
        # coordinates occur across H and three two-bit guards.
        bits = [sum(1 << j for j in range(256) if j >> i & 1) for i in range(8)]
        guards = [x & y for x, y in combinations(bits, 2)]
        # H excludes the witness, so by permutation H = 00 or H = 01.
        universe = (1 << 256) - 1
        for h in (universe & ~bits[0] & ~bits[1], ~bits[0] & bits[1]):
            self.assertEqual(h.bit_count(), 64)
            minimum = min(
                (h & ~(g1 | g2 | g3)).bit_count()
                for g1, g2, g3 in combinations_with_replacement(guards, 3)
            )
            self.assertGreaterEqual(minimum, 8)

    def test_collision_bound(self):
        # For dimension two count row pairs with multiplicity. Each bit has
        # six balanced columns, giving weights 1,2,2,1 on 00,01,10,11.
        sample = range(4)
        subsets = [[i for i in sample if mask >> i & 1] for mask in range(16)]
        for e, f in product(subsets, repeat=2):
            joint = F(sum(2 ** (x ^ y).bit_count() for x in e for y in f), 36)
            self.assertGreaterEqual(joint**2, F(len(e) * len(f), 16) ** 3)
