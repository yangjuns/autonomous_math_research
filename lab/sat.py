"""Signed positive variable IDs. No propagation, decomposition or early UNSAT."""

from functools import cache
from itertools import combinations, product


def canonical(clauses):
    result = set()
    for c in clauses:
        if any(type(x) is not int or not x for x in c):
            raise ValueError("expected nonzero integer literals")
        if len(set(map(abs, c))) != len(c):
            raise ValueError("repeated variable")
        result.add(tuple(sorted(c)))
    return tuple(sorted(result))


def variables(f):
    return sorted({abs(x) for c in f for x in c})


def restrict(f, literal):
    return tuple(
        sorted({tuple(x for x in c if x != -literal) for c in f if literal not in c})
    )


def qualifies(f):
    return all(len(c) <= 2 for c in f)


def fixed(clauses):
    """Exhaustive reference implementation, independent of triple coverage."""
    f = canonical(clauses)
    xs = variables(f)
    for k in range(len(xs) + 1):
        for chosen in combinations(xs, k):
            for assignment in product(*[(-x, x) for x in chosen]):
                residual = f
                for literal in assignment:
                    residual = restrict(residual, literal)
                if not qualifies(residual):
                    break
            else:
                return chosen


def coverage(clauses):
    """Minimum hitting set by branching on one uncovered triple."""
    triples = frozenset(
        t for c in canonical(clauses) for t in combinations(sorted(map(abs, c)), 3)
    )

    @cache
    def solve(rest):
        if not rest:
            return ()
        return min(
            ((x,) + solve(frozenset(t for t in rest if x not in t)) for x in min(rest)),
            key=len,
        )

    return solve(triples)


def adaptive(clauses):
    """Exact minimax with depth cutoffs. Tree nodes are [query, false, true]."""

    @cache
    def search(f, depth):
        wide = [c for c in f if len(c) > 2]
        if not wide:
            return True, None
        # An adversary can falsify every query in disjoint clauses.
        used = set()
        needed = 0
        for c in sorted(wide, key=len, reverse=True):
            if used.isdisjoint(map(abs, c)):
                used.update(map(abs, c))
                needed += len(c) - 2
        if needed > depth:
            return False, None
        for x in sorted(
            variables(wide), key=lambda x: -sum(x in c or -x in c for c in wide)
        ):
            ok, left = search(restrict(f, -x), depth - 1)
            if ok:
                ok, right = search(restrict(f, x), depth - 1)
                if ok:
                    return True, [x, left, right]
        return False, None

    f = canonical(clauses)
    for depth in range(len(variables(f)) + 1):
        ok, tree = search(f, depth)
        if ok:
            return depth, tree
