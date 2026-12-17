"""Local certificate for the 5 by 5 split grid, independent of cloud samples."""

from itertools import combinations, product
from math import comb


def cut_bound(q):
    # Only consider a smaller shore of a balanced cut.
    least = 3 * q * q
    for a, b, x, y in product(range(q + 1), repeat=4):
        if a + x > q or b + y > q:
            continue
        for h in range(q * x + a, q * x + a * (q - 1) + 1):
            for v in range(q * y + b, q * y + b * (q - 1) + 1):
                if not 2 * q * q <= 3 * (h + v) <= 3 * q * q:
                    continue
                forced = x * (q - b - y) + y * (q - a - x)
                pairs = min(h, v, (a + x) * (b + y))
                least = min(least, 2 * (a + b) + max(forced, h + v - 2 * pairs))
    return least


def grid(q):
    for i, j in product(range(q), repeat=2):
        h = i * q + j
        v = q * q + h
        yield h, i * q + (j + 1) % q
        yield v, q * q + ((i + 1) % q) * q + j
        yield h, v


def check(q=5):
    if not __debug__:
        raise RuntimeError("certificate checks require assertions")
    bound = cut_bound(q)
    assert bound >= 10  # width 7 and 2 removed edges
    n = 2 * q * q
    edges = list(grid(q))
    assert len({tuple(sorted(e)) for e in edges}) == len(edges) == 3 * q * q
    assert all(u != v and 0 <= min(u, v) <= max(u, v) < n for u, v in edges)
    # Encode vertex equations as bit masks, one bit per edge.
    stars = [0] * n
    for i, (u, v) in enumerate(edges):
        stars[u] |= 1 << i
        stars[v] |= 1 << i
    assert all(row.bit_count() == 3 for row in stars)
    # Row reduction carries both RHS (all even and one odd) at once.
    # Bits 2 and 1 track the pins. Bit 0 tracks the single odd charge.
    # Record the dependencies so all four pins can be checked together.
    cases = 0
    for i, j in combinations(range(len(edges)), 2):
        pins = (1 << i) | (1 << j)
        basis = {}
        dependencies = []
        for k, row in enumerate(stars):
            row = (
                ((row & ~pins) << 3)
                | (((row >> i) & 1) << 2)
                | (((row >> j) & 1) << 1)
                | (k == 0)
            )
            while row >= 8:
                pivot = row.bit_length()
                if pivot not in basis:
                    basis[pivot] = row
                    break
                row ^= basis[pivot]
            else:
                dependencies.append(row)
        # Only dependence has both pin coefficients zero and charge one.
        assert len(basis) == n - 1 and dependencies == [1]
        cases += 4
    assert cases == 4 * comb(len(edges), 2)
    return {
        "vertices": n,
        "variables": len(edges),
        "balanced_cut_lower": bound,
        "pairs": cases // 4,
        "branches": cases,
        "even_models_per_branch": 2 ** (len(edges) - 2 - n + 1),
    }


if __name__ == "__main__":
    print(check())
