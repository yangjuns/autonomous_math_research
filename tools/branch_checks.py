"""Bounded checks for the four branch trials. Never execute a submitted argument."""

from itertools import combinations
from math import gcd

from lab.providers import integer, parse


def sat(rows):
    if not 8 <= len(rows) <= 24:
        raise ValueError
    clauses = set()
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError
        clause = frozenset(integer(x, -9, 9) for x in row)
        if 0 in clause or len(set(map(abs, clause))) != 3 or clause in clauses:
            raise ValueError
        # No pair of clauses may differ in the sign of just one literal.
        if any(clause ^ {x, -x} in clauses for x in clause):
            raise ValueError
        clauses.add(clause)
    if set().union(*clauses) != set(range(-9, 10)) - {0}:
        raise ValueError
    essential = set()
    for mask in range(512):
        true = {i if mask & (1 << (i - 1)) else -i for i in range(1, 10)}
        missed = [c for c in clauses if true.isdisjoint(c)]
        if not missed:
            return {"passed": False, "reason": "satisfiable"}
        if len(missed) == 1:
            essential.add(missed[0])
    return {
        "passed": essential == clauses,
        "clauses": len(rows),
        "goal": len(rows) < 24,
    }


def graph(n, edges):
    if not isinstance(edges, list) or not 1 <= len(edges) <= n * (n - 1) // 2:
        raise ValueError
    adj = [set() for _ in range(n)]
    for edge in edges:
        if not isinstance(edge, list) or len(edge) != 2:
            raise ValueError
        u, v = (integer(x, 0, n - 1) for x in edge)
        if u == v or v in adj[u]:
            raise ValueError
        adj[u].add(v)
        adj[v].add(u)
    return adj


def colorable(adj, vertices):
    order = sorted(vertices, key=lambda v: -len(adj[v]))
    colors = [set() for _ in range(3)]

    def visit(pos):
        if pos == len(order):
            return True
        v = order[pos]
        for bucket in colors:
            if adj[v].isdisjoint(bucket):
                bucket.add(v)
                if visit(pos + 1):
                    return True
                bucket.remove(v)
                if not bucket:  # Other unused colors are interchangeable.
                    break
        return False

    return visit(0)


def coloring(rows):
    adj = graph(15, rows)
    if (
        len(rows) > 28
        or min(map(len, adj)) < 3
        or any(adj[u] & adj[v] for u, v in rows)
    ):
        raise ValueError
    vertices = set(range(15))
    passed = not colorable(adj, vertices) and all(
        colorable(adj, vertices - {v}) for v in vertices
    )
    return {"passed": passed, "edges": len(rows), "goal": len(rows) < 28}


def trace_counts(adj):
    n = len(adj)
    paths = [[int(i == j) for j in range(n)] for i in range(n)]
    for _ in range(n):
        paths = [[sum(paths[k][j] for k in row) for j in range(n)] for row in adj]
        yield sum(paths[i][i] for i in range(n))


def clique(rows):
    if len(rows) != 3:
        raise ValueError
    n = integer(rows[0], 7, 12)
    pair = [graph(n, edges) for edges in rows[1:]]
    if {len(row) for adj in pair for row in adj} != {6}:
        raise ValueError

    def profile(adj):
        common = sorted(
            (i in adj[j], len(adj[i] & adj[j])) for i, j in combinations(range(n), 2)
        )
        return common, list(trace_counts(adj))

    counts = [
        sum(
            all(u in adj[v] for u, v in combinations(group, 2))
            for group in combinations(range(n), 4)
        )
        for adj in pair
    ]
    passed = (counts[0] == 0) != (counts[1] == 0) and profile(pair[0]) == profile(
        pair[1]
    )
    return {"passed": passed, "vertices": n, "four_cliques": counts, "goal": n < 12}


def subset(rows):
    if len(rows) != 10:
        raise ValueError
    numbers = {integer(x, 1, 250) for x in rows}
    total = sum(numbers)
    if len(numbers) != 10 or total % 2 or gcd(*numbers) != 1:
        raise ValueError
    target = total // 2
    sums = {0}
    for x in numbers:
        sums.update({s + x for s in sums})
    if target in sums or not {target - 1, target + 1} <= sums:
        return {"passed": False, "reason": "missing isolated gap"}
    limit = 1
    for m in range(2, 257):
        if not any((s - target) % m == 0 for s in sums):
            break
        limit = m
    return {
        "passed": limit >= 128,
        "target": target,
        "through": limit,
        "goal": limit == 256,
    }


def review(index, response):
    try:
        check = (sat, coloring, clique, subset)[integer(index, 0, 3)]
        raw = parse(response["text"])["result"]
        if not isinstance(raw, str) or len(raw) > 4096:
            raise ValueError
        rows = parse(raw)
        if not isinstance(rows, list):
            raise ValueError
        result = check(rows)
        goal = result.pop("goal", False)
        return dict(result, improved=result["passed"] and goal)
    except (ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError):
        return {"passed": False, "reason": "invalid witness", "improved": False}
