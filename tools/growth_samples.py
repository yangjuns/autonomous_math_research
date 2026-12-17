"""Exact finite-difference checks for docs/GROWTH_SAMPLES.md."""

import json
from math import comb


def differences(values):
    while values:
        yield values
        values = [b - a for a, b in zip(values, values[1:])]


def check():
    examples = []
    for m in range(1, 33):
        ns = range(1, 2 * m + 3)
        delayed = [n + (1 << n) * comb(n - 1, m) for n in ns]
        if delayed[:m] != list(ns[:m]) or delayed[m] != m + 1 + (1 << (m + 1)):
            raise AssertionError(f"wrong first mismatch for m={m}")
        if any(min(row) < 0 for row in differences(delayed)):
            raise AssertionError(f"negative forward difference for m={m}")

        # Degree m. Exactly m samples agree with the linear function.
        polynomial = [n + comb(n - 1, m) for n in ns]
        if polynomial[:m] != delayed[:m] or polynomial[m] != m + 2:
            raise AssertionError(f"wrong polynomial control for m={m}")
        # Extend the first m+1 samples using the last entry of each row.
        predicted = sum(row[-1] for row in differences(polynomial[:m + 1]))
        if predicted != polynomial[m + 1]:
            raise AssertionError(f"wrong extrapolation for m={m}")
        if m in (1, 10, 32):
            examples.append({"matched": m, "linear_next": m + 1, "delayed_next": delayed[m]})
    return {"prefixes_checked": 32, "examples": examples}


if __name__ == "__main__":
    print(json.dumps(check()))
