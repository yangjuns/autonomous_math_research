"""Compare the integer accumulation with the original exact fractional sum."""

import unittest
from fractions import Fraction

from tools import parity_prequeries as parity


class RectangleMassTest(unittest.TestCase):
    def test_common_denominator(self):
        left = set(range(32))
        edges, blocks = parity.split(6, left)
        m = len(edges)
        full = (1 << m) - 1
        coins = [0]
        for block in blocks:
            coins += [x | block for x in coins]
        for rows in ([], [0], [1, 1], [0x534AF93BEAB01D, 0xAFE200DE31A]):
            with self.subTest(rows=rows):
                xs, ys = [
                    parity.kernel_sizes(m, [
                        sum((r >> pair[side] & 1) << i for i, pair in enumerate(edges))
                        for r in rows
                    ]) for side in (0, 1)
                ]
                maximum = max(
                    sum(Fraction(xs[a & s] * ys[(full ^ a) & ~s],
                                 xs[a] * ys[full ^ a]) for a in coins)
                    for s in range(1 << m)
                ) / len(coins)
                self.assertEqual(parity.rectangles(6, left, rows),
                                 (maximum, len(coins), 1 << m))
