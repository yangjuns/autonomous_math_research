"""Enumerate uniform bit strings to check a rare, expensive event."""

import json
from fractions import Fraction
from itertools import product


def check():
    rows = []
    for n in range(1, 13):
        size = 2**n
        costs = [1 if any(bits) else size for bits in product((0, 1), repeat=n)]
        mean = Fraction(sum(costs), len(costs))
        peak = max(costs)
        if len(costs) != size or mean != 2 - Fraction(1, size) or peak != size:
            raise AssertionError(f"mean or maximum mismatch at n={n}")
        second = Fraction(sum(x * x for x in costs), size)
        if second != size + 1 - Fraction(1, size):
            raise AssertionError(f"second moment mismatch at n={n}")
        rows.append(dict(n=n, mean=str(mean), maximum=peak, second_moment=str(second)))
    return {"rows": rows}


if __name__ == "__main__":
    print(json.dumps(check()))
