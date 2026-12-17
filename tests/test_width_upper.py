"""Exact interval certificate for docs/WIDTH_UPPER.md."""

import unittest
from fractions import Fraction as F
from functools import cache

C = F(251, 25)
T = 1 / C
A = F(1, 4) - 2 * T
Z = (4 * A - F(1, 32)) / 3


@cache
def log_upper(x):
    """Upper bound ln(x) by range reduction and a geometric tail."""
    if x > 2:
        return log_upper(F(2)) + log_upper(x / 2)
    assert 1 <= x <= 2
    r = (x - 1) / (x + 1)
    return 2 * (r + r**3 / 3 + r**5 / 5 + r**7 / (7 * (1 - r**2)))


def guard_weight(low, high):
    """Upper bound the sum of incident intersection masses divided by p."""
    def entropy(x):
        bias = 2 * x / high - 1
        return bias**2 * (1 + bias**2 / 6)

    def ratio(x):
        return x / ((2 * A - x) * (2 * x - high))

    coefficient = 3 / entropy(A)
    if high > Z:
        for i in range(32):
            left = Z + i * (high - Z) / 32
            right = Z + (i + 1) * (high - Z) / 32
            bias = 2 * left / high - 1
            value = (
                2 * log_upper(1 / (2 * left))
                * (high * max(ratio(left), ratio(right))) ** 2
                / (1 + bias**2 / 6)
            )
            coefficient = max(coefficient, value)
    return coefficient * A * log_upper(1 / low) / low


def certify(low, high, depth=0):
    weight = guard_weight(low, high)
    for n in range(1, 14):
        if (1 - (1 - 4 * low) ** n) / low + 4 * weight / 6**n <= C:
            return [(low, high, n)]
    if depth >= 16:
        raise AssertionError((low, high))
    mid = (low + high) / 2
    return certify(low, mid, depth + 1) + certify(mid, high, depth + 1)


class WidthUpperTest(unittest.TestCase):
    def test_intervals(self):
        self.assertTrue(0 < A < Z < T < 2 * A)
        intervals = certify(A, T)
        self.assertEqual(len(intervals), 31)
        self.assertEqual(intervals[0][0], A)
        self.assertEqual(intervals[-1][1], T)
        for previous, current in zip(intervals, intervals[1:]):
            self.assertEqual(previous[1], current[0])
