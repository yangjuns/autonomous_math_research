"""Exact finite inequalities for docs/WIDTH_ROUNDING3.md.

Run from the project root with python3 -m tools.rounding3.
"""

from fractions import Fraction as F

from tests.test_width_rounding import sqrt_upper
from tests.test_width_rounding2 import guard_weight

T = F(20, 199)
M = F(199, 2000)
TAILS = F(1, 15)
MIN_P = F(1, 4) - 2 * T
A = F(1, 4) - 2 * M


def check_parameters():
    conditions = {
        "two-bit guards": 0 < MIN_P < M < T < F(1, 6),
        "uncovered subcube": 3 * (T - M) < F(1, 32),
        "marked omission at M": TAILS * (F(1, 4) - M) >= 1 - M / T,
        "marked margin increases": 1 / T > TAILS,
        "no incident guards on heads": TAILS <= MIN_P / T,
        "entropy interval": 0 < A < (4 * A - F(1, 32)) / 3 < T < 2 * A,
        "restricted query probability": 4 * (T - A) <= F(1, 4),
        "two-row factor": 1 + F(8, 9) * F(3, 4) >= F(5, 3),
        "positive decreasing early bound": 4 * T < 1 and 9 * T**2 < 4,
    }
    for label, ok in conditions.items():
        if not ok:
            raise ArithmeticError(label)


def margins(low, high):
    """Yield cutoffs and lower bounds on the omission surplus for [low, high]."""
    if not A <= low <= high <= T:
        raise ValueError("interval outside certificate")
    weight = guard_weight(low, high, A)
    correction = sqrt_upper(weight * (1 - low) / low)
    early = 1 - 4 * high + 3 * high**3
    for n in range(1, 17):
        keep = (1 - F(5, 3) * low) ** n
        residual = keep * weight + (1 - keep) * correction
        omitted = early**n - 4 * high * residual / 6**n
        yield n, (1 - TAILS) * omitted - (1 - low / T)


def intervals(low=A, high=T, depth=0):
    """Bisect until a single cutoff certifies the entire interval."""
    for n, margin in margins(low, high):
        if margin >= 0:
            yield low, high, n, margin
            return
    if depth >= 24:
        raise ArithmeticError((low, high))
    middle = (low + high) / 2
    yield from intervals(low, middle, depth + 1)
    yield from intervals(middle, high, depth + 1)


if __name__ == "__main__":
    check_parameters()
    rows = list(intervals())
    print(f"b/h <= {1/T} for h > 0, {len(rows)} intervals")
    print("cutoffs", sorted({n for _, _, n, _ in rows}))
    minimum = min(row[3] for row in rows)
    print("minimum surplus rounded down in millionths", minimum // F(1, 10**6))
