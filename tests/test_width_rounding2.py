"""Rational certificate for docs/WIDTH_ROUNDING2.md."""

import unittest
from fractions import Fraction as F
from math import comb

from tests.test_width_rounding import sqrt_upper
from tests.test_width_upper import log_upper


T = F(1000015, 10**7)
M = F(999996, 10**7)
N = F(96, 1000)
TAILS = F(135, 1000)
R = (F(1, 8) - (T - M)) / 2
SURVIVAL = F(1, 8)**2 * F(7, 8)**14


def guard_weight(low, high, a):
    """Interval estimate from WIDTH_UPPER.md."""
    z = (4 * a - F(1, 32)) / 3

    def entropy(x):
        bias = 2 * x / high - 1
        return bias**2 * (1 + bias**2 / 6)

    def ratio(x):
        return x / ((2 * a - x) * (2 * x - high))

    coefficient = 3 / entropy(a)
    if high > z:
        for i in range(16):
            left = z + i * (high - z) / 16
            right = z + (i + 1) * (high - z) / 16
            bias = 2 * left / high - 1
            value = (
                2 * log_upper(1 / (2 * left))
                * (high * max(ratio(left), ratio(right))) ** 2
                / (1 + bias**2 / 6)
            )
            coefficient = max(coefficient, value)
    return coefficient * a * log_upper(1 / low) / low


def certify(low, high, a, chance, depth=0):
    assert a <= low <= high < 2 * a
    weight = guard_weight(low, high, a)
    correction = sqrt_upper(weight * (1 - low) / low)
    for n in range(1, 32):
        keep = (1 - F(3, 2) * low) ** n
        residual = keep * weight + (1 - keep) * correction
        omitted = (1 - 4 * high) ** n - 4 * high * residual / 6**n
        if omitted * chance >= 1 - low / T:
            return 1
    if depth >= 32:
        raise AssertionError((low, high, a, chance))
    mid = (low + high) / 2
    return certify(low, mid, a, chance, depth + 1) + certify(
        mid, high, a, chance, depth + 1
    )


class Rounding2Test(unittest.TestCase):
    def test_biases(self):
        tail = sum((i - 8) * comb(15, i) for i in range(9, 16))
        self.assertLess(8 * T + F(tail, 2**17), 15 * (R - (T - M)))
        self.assertTrue(T - M < R and 2 * R > T)

    def test_intervals(self):
        a = F(1, 4) - 2 * T
        self.assertLess(4 * (T - a), F(1, 4))
        self.assertTrue(a < N < M < T < F(1, 6))
        self.assertEqual(certify(a, N, a, F(1)), 43)
        self.assertEqual(certify(N, T, F(1, 4) - 2 * M, 1 - TAILS), 27)
        self.assertEqual(certify(M, T, F(1, 4) - N - T, TAILS * SURVIVAL), 1)
