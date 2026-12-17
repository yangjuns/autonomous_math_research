"""Rational parameter certificate for docs/WIDTH_PARAMETER_CHECK.md."""

import unittest
from fractions import Fraction as F
from itertools import pairwise

from tests.test_width_rounding import sqrt_upper
from tests.test_width_rounding2 import guard_weight

C = F(1243, 125)
T = 1 / C
M = F(4973, 50000)
PI = F(68561, 940875)
P_MIN = F(1, 4) - 2 * T
A = F(1, 4) - 2 * M
Z = (4 * A - F(1, 32)) / 3


def certificate(low, high, depth=0):
    """Bisect until one cutoff works for every p in this closed interval."""
    weight = guard_weight(low, high, A)
    correction = sqrt_upper(weight * (1 - low) / low)
    early = 1 - 4 * high + 3 * high**3
    for n in range(2, 8):
        r = (1 - F(5, 3) * low) ** n
        late = 4 * high * (r * weight + (1 - r) * correction) / 6**n
        margin = (1 - PI) * (early**n - late) - (1 - C * low)
        if margin >= 0:
            yield low, high, n, margin
            return
    if depth >= 24:
        raise ArithmeticError((low, high))
    mid = (low + high) / 2
    yield from certificate(low, mid, depth + 1)
    yield from certificate(mid, high, depth + 1)


class WidthParameterTest(unittest.TestCase):
    def test_hypotheses(self):
        self.assertLess(C, F(199, 20))
        self.assertTrue(0 < P_MIN < M < T < F(1, 6))
        self.assertTrue(0 < PI < 1)
        self.assertLess(3 * (T - M), F(1, 32))
        self.assertEqual(PI * (F(1, 4) - M), 1 - M / T)
        self.assertGreater(C, PI)
        self.assertLessEqual(PI, P_MIN / T)
        self.assertEqual(A, F(1277, 25000))
        self.assertTrue(0 < A < Z < T < 2 * A)
        self.assertLess(4 * (T - A), F(1, 4))
        self.assertGreaterEqual(1 + F(8, 9) * F(3, 4), F(5, 3))
        self.assertLess(4 * T, 1)
        self.assertLess(9 * T**2, 4)
        self.assertGreater(1 - F(5, 3) * T, 0)

    def test_intervals(self):
        rows = list(certificate(A, T))
        self.assertEqual(len(rows), 107)
        self.assertEqual(rows[0][0], A)
        self.assertEqual(rows[-1][1], T)
        for previous, current in pairwise(rows):
            self.assertEqual(previous[1], current[0])
        self.assertTrue(all(A <= low < high <= T for low, high, _, _ in rows))
        self.assertEqual({row[2] for row in rows}, set(range(2, 8)))
        self.assertGreater(min(row[3] for row in rows), F(5, 10**6))
