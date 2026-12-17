"""Small exhaustive checks for docs/CONNECTED_PARITY.md, using signed literals."""

from collections import Counter
from itertools import combinations


def clauses(m):
    """Variables 1..m are controls, followed by m consecutive pairs."""
    if m < 2:
        raise ValueError("both groups must be nonempty")
    for i in range(m):
        x = m + 2 * i + 1
        y = x + 1
        for j in range(1, m + 1):
            guard = -j if i % 2 == 0 else j
            yield (guard, x, y)
            yield (guard, -x, -y)


def _connected(adj, removed):
    left = set(adj).difference(removed)
    todo = [left.pop()]
    while todo:
        new = adj[todo.pop()] & left
        todo.extend(new)
        left.difference_update(new)
    return not left


def check(m):
    cnf = list(clauses(m))
    n = 3 * m
    variables = range(1, n + 1)
    assert len(cnf) == len(set(cnf)) == 2 * m * m
    assert {lit for clause in cnf for lit in clause} == set(variables) | {-i for i in variables}

    adj = {v: set() for v in variables}
    for clause in cnf:
        support = set(map(abs, clause))
        assert len(clause) == len(support) == 3
        for v in support:
            adj[v].update(support - {v})
    for k in range(m):
        for removed in combinations(variables, k):
            assert _connected(adj, removed)
    assert not _connected(adj, range(1, m + 1))

    models = []
    essential = set()
    for word in range(1 << n):
        true = {v if word & (1 << (v - 1)) else -v for v in variables}
        failed = [c for c in cnf if true.isdisjoint(c)]
        if not failed:
            models.append(word)
        if len(failed) == 1:
            essential.add(failed[0])
    assert essential == set(cnf)
    for mask in range(1, 1 << n):
        assert {(word & mask).bit_count() % 2 for word in models} == {0, 1}

    restrictions = 0
    for k in range(m + 1):
        for bits in combinations(range(n), k):
            mask = sum(1 << i for i in bits)
            histogram = Counter(word & mask for word in models)
            assert all(count % 2 == 0 for count in histogram.values())
            restrictions += 1 << k  # Missing bins have zero completions.

    witness = 1 | sum(1 << (m + 2 * i) for i in range(m))
    odd = sum(word & witness == 0 for word in models)
    assert odd == (1 << ((m + 1) // 2)) + (1 << (m - 1)) - 1

    # On six variables directly evaluate every ordered pair of linear forms.
    if m == 2:
        for a in range(1 << n):
            for b in range(1 << n):
                bins = Counter(((w & a).bit_count() % 2, (w & b).bit_count() % 2)
                               for w in models)
                assert all(count % 2 == 0 for count in bins.values())

    return dict(m=m, clauses=len(cnf), solutions=len(models),
                restrictions=restrictions, witness_solutions=odd)


if __name__ == "__main__":
    for size in (2, 3, 4):
        print(check(size))
