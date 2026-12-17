"""Exact arithmetic for the factor-ten proof in docs/WIDTH_ROUNDING.md."""

import unittest
from fractions import Fraction as F
from math import isqrt

from tests.test_width_upper import log_upper

A = F(1, 20) - F(1, 10**12)
T = F(1, 10)
Z = (4 * A - F(1, 32)) / 3
EPSILON = F(1, 10**6)


def guard_weight(low, high):
    """Specialize the entropy bound of WIDTH_UPPER.md to a = 1/20."""
    def entropy(x):
        bias = 2 * x / high - 1
        return bias**2 * (1 + bias**2 / 6)

    def ratio(x):
        return x / ((2 * A - x) * (2 * x - high))

    coefficient = 3 / entropy(A)
    if high > Z:
        for i in range(16):
            left = Z + i * (high - Z) / 16
            right = Z + (i + 1) * (high - Z) / 16
            bias = 2 * left / high - 1
            value = (
                2 * log_upper(1 / (2 * left))
                * (high * max(ratio(left), ratio(right))) ** 2
                / (1 + bias**2 / 6)
            )
            coefficient = max(coefficient, value)
    return coefficient * A * log_upper(1 / low) / low


def sqrt_upper(x):
    scale = 10**6
    return F(isqrt((scale**2 * x).__floor__()) + 1, scale)


def certify(low, high, depth=0):
    weight = guard_weight(low, high)
    correction = sqrt_upper(weight * (1 - low) / low)
    for n in range(1, 25):
        keep = (1 - F(3, 2) * low) ** n
        residual = keep * weight + (1 - keep) * correction
        if (1 - (1 - 4 * low) ** n) / low + 4 * residual / 6**n <= 10 - F(1, 10**12):
            return [(low, high, n)]
    if depth >= 30:
        raise AssertionError((low, high))
    mid = (low + high) / 2
    return certify(low, mid, depth + 1) + certify(mid, high, depth + 1)


class RoundingTest(unittest.TestCase):
    def test_intervals(self):
        intervals = certify(A, T - EPSILON)
        self.assertEqual(len(intervals), 35)
        self.assertEqual(intervals[0][0], A)
        self.assertEqual(intervals[-1][1], T - EPSILON)
        for previous, current in zip(intervals, intervals[1:]):
            self.assertEqual(previous[1], current[0])

    def test_endpoint(self):
        self.assertLess(log_upper(F(10)), F(12, 5))
        self.assertLess(log_upper(F(101, 10)), F(12, 5))
        self.assertLess(F(29, 1000)**2 * (16 / F(5999, 10000))**7, 3000**2)
        self.assertLess(600**40, 10**114)
        self.assertLess(F(1, 36), F(5999, 10000)**7)
        self.assertLess(11 * 2**1002, 10**400)
        self.assertLess((F(101, 1000) * F(12, 5) / F(99, 100))**2, F(7, 100))
        self.assertLess(2 * A * T * F(12, 5)**2, F(3, 50))
        self.assertLess(F(1, 6)**2, F(3, 5)**7)
        self.assertLess((4 * T * F(3, 50))**2 * F(100, 3)**7 * EPSILON, 100)
