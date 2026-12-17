"""Finite consistency checks for the block argument. Standard library only."""

from fractions import Fraction
from itertools import combinations
from math import exp
from random import Random


def check_boundary(k):
    n = 1 << k
    masks = [sum(1 << (v ^ (1 << j)) for j in range(k)) for v in range(n)]
    for vertices in range(1 << n):
        outside = sum(
            not (vertices & (1 << v)) and bool(vertices & masks[v]) for v in range(n)
        )
        size = vertices.bit_count()
        assert k * (outside * n) ** 2 >= (size * (n - size)) ** 2


def split(k, left):
    n = 1 << k
    assert n <= 3 * len(left) <= 2 * n
    edges = []
    used = set()
    for u in sorted(left):
        for j in range(k):
            v = u ^ (1 << j)
            if v not in left and v not in used:
                edges.append((u, v))
                used.add(v)
                break
    total = len(edges)
    assert 144 * k * total**2 >= n**2

    def heavier(items, label):
        buckets = [[], []]
        for edge in items:
            buckets[label(edge[0]).bit_count() % 2].append(edge)
        return max(buckets, key=len)

    edges = heavier(edges, lambda u: u)
    counts = [0] * k
    for u, v in edges:
        counts[(u ^ v).bit_length() - 1] += 1
    mask = sum(1 << j for j in sorted(range(k), key=counts.__getitem__)[: k // 2])
    edges = [(u, v) for u, v in edges if (u & mask) == (v & mask)]
    edges = heavier(edges, lambda u: u & mask)
    assert len(edges) * 8 >= total
    assert len({v for pair in edges for v in pair}) == 2 * len(edges)
    blocks = {}
    for j, (u, v) in enumerate(edges):
        assert u in left and v not in left and (u ^ v).bit_count() == 1
        blocks[u & mask] = blocks.get(u & mask, 0) | (1 << j)
        for s, t in edges[:j]:
            assert min((u ^ s).bit_count(), (v ^ t).bit_count()) >= 2
            if u & mask != s & mask:
                assert min((u ^ t).bit_count(), (v ^ s).bit_count()) >= 2
    return edges, list(blocks.values())


def kernel_sizes(m, rows):
    # Directly enumerate bit strings, without invoking rank estimates.
    counts = [
        int(all((x & r).bit_count() % 2 == 0 for r in rows)) for x in range(1 << m)
    ]
    for i in range(m):
        bit = 1 << i
        for x in range(1 << m):
            if x & bit:
                counts[x] += counts[x ^ bit]
    return counts


def rectangles(k, left, rows):
    edges, blocks = split(k, left)
    m = len(edges)
    full = (1 << m) - 1
    bound = 1 << ((k + 1) // 2)
    coins = [0]
    for block in blocks:
        coins += [x | block for x in coins]

    def get_rows(side):
        return [
            sum(((r >> edge[side]) & 1) << j for j, edge in enumerate(edges))
            for r in rows
        ]

    xs = kernel_sizes(m, get_rows(0))
    ys = kernel_sizes(m, get_rows(1))
    for a in coins:
        b = full ^ a
        assert xs[a] * ys[b] >= 2 ** (m - 2 * len(rows))
        # All pairs in this conditional sample space are independent, even
        # when additional unmatched edges are present within a block.
        for j, (u, _) in enumerate(edges):
            for h, (_, v) in enumerate(edges):
                if (a >> j) & (b >> h) & 1:
                    assert (u ^ v).bit_count() != 1

    # Every accepting rectangle is covered by one of these maximal supports.
    # We allow extra rectangles by ignoring all nonmatching edges here.
    # Every count is the size of a binary kernel on a subset, a power of two.
    # Thus the largest denominator is a common multiple. Check divisibility
    # directly; keep the whole mass computation exact with integer addition.
    denom = max(xs[a] * ys[full ^ a] for a in coins)
    terms = []
    for a in coins:
        b = full ^ a
        scale, rem = divmod(denom, xs[a] * ys[b])
        assert not rem
        terms.append((a, b, scale))
    best = 0
    for support in range(1 << m):
        mass = 0
        for a, b, scale in terms:
            mass += xs[a & support] * ys[b & ~support] * scale
        best = max(best, mass)
    maximum = Fraction(best, denom * len(coins))
    estimate = 2 ** (2 * len(rows) / bound) * exp(-m / (4 * bound))
    assert float(maximum) <= estimate + 1e-12
    return maximum, len(coins), 1 << m


def check():
    if not __debug__:
        raise RuntimeError("certificate checks require assertions")
    cuts = []
    masses = []
    for k in range(1, 5):
        n = 1 << k
        check_boundary(k)
        count = 0
        for size in range((n + 2) // 3, 2 * n // 3 + 1):
            for vertices in combinations(range(n), size):
                split(k, set(vertices))
                count += 1
        cuts.append(count)
    k = 6
    n = 1 << k
    left = set(range(n // 2))
    random = Random(30)
    for q in range(3):
        results = [
            rectangles(k, left, [random.getrandbits(n) for _ in range(q)])
            for _ in range(32 if q else 1)
        ]
        maximum, coins, supports = max(results)
        assert (coins, supports) == (16, 256)
        masses.append(str(maximum))
    if cuts != [2, 6, 182, 51766] or masses != ["625/4096", "71/256", "223/512"]:
        raise AssertionError("unexpected split counts or support masses")
    return {"balanced_cuts": cuts, "max_support_masses": masses}


if __name__ == "__main__":
    print(check())
