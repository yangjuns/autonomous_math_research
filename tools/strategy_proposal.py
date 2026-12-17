"""Exhaustive parity-query controls for docs/STRATEGY_PROPOSAL.md."""

from itertools import combinations


def _rank(rows):
    basis = {}
    for row in rows:
        while row:
            i = row.bit_length()
            if i not in basis:
                basis[i] = row
                break
            row ^= basis[i]
    return len(basis)


def _tripartite(m):
    n = 3*m
    edges = [(1 << i) | (1 << j) for i, j in combinations(range(n), 2) if i//m != j//m]
    solutions = [x for x in range(1 << n) if all(x & e != e for e in edges)]
    checked = 0
    for k in range(m):
        for bits in combinations(range(n), k):
            mask = sum(1 << i for i in bits)
            odd = set()
            for x in solutions:
                odd.symmetric_difference_update({x & mask})
            if odd:
                raise AssertionError((m, mask, odd))
            checked += 1 << k
    if sum(x & ((1 << m)-1) == (1 << m)-1 for x in solutions) != 1:
        raise AssertionError("whole part did not isolate")
    return dict(part_size=m, solutions=len(solutions), restrictions=checked)


def strategy():
    """Exhaust all independent 2-sparse query bases on four hidden bits."""
    n = 4
    words = range(1 << n)
    sparse = [x for x in words if 1 <= x.bit_count() <= 2]
    # A cube is a truth-table mask. For free coordinates S, each fixed
    # assignment has probability 2^|S| / 4^n under the auxiliary distribution.
    cubes = {}
    for free in words:
        groups = {}
        for x in words:
            groups[x & ~free] = groups.get(x & ~free, 0) | (1 << x)
        cubes[free] = list(groups.values())

    by_rank = []
    maxima = []
    total = 0
    for r in range(n + 1):
        fixed_best = best = 0
        for rows in combinations(sparse, r):
            if _rank(rows) != r:
                continue
            fibers = [0] * (1 << r)
            for x in words:
                rhs = sum(((x & a).bit_count() % 2) << i for i, a in enumerate(rows))
                fibers[rhs] |= 1 << x
            predicted = 0
            for free in words:
                k = free.bit_count()
                s = _rank([row & free for row in rows])
                if s == k:
                    predicted += 1 << (n - r + k)
            for fiber in fibers:
                total += 1
                numerator = sum(
                    ((fiber & cube).bit_count() % 2) << free.bit_count()
                    for free in words for cube in cubes[free]
                )
                if numerator != predicted:
                    raise AssertionError((rows, fiber, predicted, numerator))
                fixed = sum((fiber & cube).bit_count() % 2
                            for free in words if free.bit_count() == 1 for cube in cubes[free])
                fixed_best = max(fixed_best, fixed)
                best = max(best, numerator)
        by_rank.append(fixed_best)
        maxima.append(best)

    # Prefixes of a chosen coordinate order. Even testing every right-hand
    # side of every proper prefix misses the subcube with its last bit free.
    control = next(c for c in cubes[8] if c & 1)
    for r in range(n):
        for rhs in range(1 << r):
            fiber = sum(1 << x for x in words if x % (1 << r) == rhs)
            if (control & fiber).bit_count() % 2:
                raise AssertionError("proper prefix saw an odd intersection")
    if max(by_rank) != 16 or total != 3081 or maxima != [16,40,100,130,81]:
        raise AssertionError((by_rank, total, maxima))
    return dict(tripartite=[_tripartite(m) for m in (1, 2, 3)], n=n, width=2, cubes=sum(map(len, cubes.values())),
                queries=total, max_odd_numerators=maxima, denominator=4**n,
                one_free_max=by_rank, one_free_denominator=32,
                prefix_counterexample=[x for x in words if control >> x & 1])


if __name__ == "__main__":
    print(strategy())
