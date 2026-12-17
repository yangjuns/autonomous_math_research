"""Small, reproducible limits of five specific decision or proof rules."""

from collections import Counter
from itertools import combinations, product


def _check(actual, expected):
    if actual != expected:
        raise AssertionError((actual, expected))


def _graph(size, edges):
    graph = [set() for _ in range(size)]
    for u, v in edges:
        if u == v or v in graph[u]:
            raise ValueError("expected a simple graph")
        graph[u].add(v)
        graph[v].add(u)
    return graph


def _possible(graph, partial):
    # Bit i means color i is still available. Only propagate singleton domains.
    domains = [7] * len(graph)
    pending = []
    for v, color in partial:
        domains[v] = 1 << color
        pending.append(v)
    while pending:
        v = pending.pop()
        for u in graph[v]:
            if domains[u] & domains[v]:
                domains[u] ^= domains[v]
                if not domains[u]:
                    return False
                if domains[u].bit_count() == 1:
                    pending.append(u)
    return True


def _colorable(graph):
    order = sorted(range(len(graph)), key=lambda i: -len(graph[i]))
    colors = [-1] * len(graph)

    def visit(i):
        if i == len(order):
            return True
        v = order[i]
        forbidden = {colors[j] for j in graph[v]}
        for color in range(3):
            if color not in forbidden:
                colors[v] = color
                if visit(i + 1):
                    return True
        colors[v] = -1
        return False

    return visit(0)


def coloring():
    edges = []
    for i in range(5):
        j = (i + 1) % 5
        edges.extend([(i, j), (i + 5, j), (i, j + 5), (i + 5, 10)])
    graph = _graph(11, edges)
    starts = [
        [(i, a), (j, b)]
        for i, j in combinations(range(11), 2)
        for a, b in product(range(3), repeat=2)
        if a != b or i not in graph[j]
    ]
    survive = sum(_possible(graph, s) for s in starts)
    valid = _colorable(graph)
    repaired = sum(
        _colorable(_graph(11, edges[:i] + edges[i + 1 :])) for i in range(20)
    )
    _check((len(starts), survive, valid, repaired), (435, 435, False, 20))
    return {
        "starts": len(starts),
        "surviving": survive,
        "colorable": valid,
        "repaired": repaired,
    }


def _ring(n):
    for i in range(n):
        yield i, (i + 1) % n
        yield i, i + n
        yield i + n, n + (i + 2) % n


def _tours(graph):
    # Start at 0, distinguish the two orientations.
    def visit(v, remaining):
        if not remaining:
            return int(0 in graph[v])
        return sum(visit(u, remaining - {u}) for u in graph[v] & remaining)

    return visit(0, set(range(1, len(graph))))


def _two_edge_cuts(graph):
    edges = [(u, v) for u, row in enumerate(graph) for v in row if u < v]
    disconnected = 0
    for removed in combinations(edges, 2):
        reached = {0}
        stack = [0]
        while stack:
            v = stack.pop()
            for u in graph[v] - reached:
                if (min(v, u), max(v, u)) not in removed:
                    reached.add(u)
                    stack.append(u)
        disconnected += len(reached) < len(graph)
    return disconnected


def cycle():
    linked = [
        (a + offset, b + offset)
        for offset in (0, 10)
        for a, b in _ring(5)
        if (a, b) != (0, 5)
    ]
    graphs = [_graph(20, _ring(10)), _graph(20, linked + [(0, 10), (5, 15)])]
    for graph in graphs:
        _check(set(map(len, graph)), {3})
        _check(Counter(len(a & b) for a, b in combinations(graph, 2)), {0: 130, 1: 60})
    tours = [_tours(g) for g in graphs]
    cuts = [_two_edge_cuts(g) for g in graphs]
    _check((tours, cuts), ([60, 0], [0, 1]))
    return {"oriented_tours": tours, "two_edge_cuts": cuts}


def clique():
    # Grid rows/columns versus six allowed offsets on the torus.
    points = list(product(range(4), repeat=2))
    offsets = {(1, 0), (3, 0), (0, 1), (0, 3), (1, 1), (3, 3)}
    edges = [[], []]
    for i, j in combinations(range(16), 2):
        x, y = points[i]
        u, v = points[j]
        if x == u or y == v:
            edges[0].append((i, j))
        if ((x - u) % 4, (y - v) % 4) in offsets:
            edges[1].append((i, j))
    counts = []
    for pairs in edges:
        graph = _graph(16, pairs)
        _check(set(map(len, graph)), {6})
        _check({len(a & b) for a, b in combinations(graph, 2)}, {2})
        counts.append(
            sum(
                all(v in graph[u] for u, v in combinations(group, 2))
                for group in combinations(range(16), 4)
            )
        )
    _check(counts, [8, 0])
    return {
        "vertices": len(points),
        "degree": 6,
        "common_neighbors": 2,
        "four_cliques": counts,
    }


def subset():
    numbers = range(29, 37)
    target = 106
    sums = [sum(c) for k in range(len(numbers) + 1) for c in combinations(numbers, k)]
    first = next(
        m for m in range(2, sum(numbers) + 2) if all((s - target) % m for s in sums)
    )
    _check((len(sums), len(set(sums)), target in sums, first), (256, 93, False, 33))
    _check(
        (max(s for s in sums if s < target), min(s for s in sums if s > target)),
        (105, 122),
    )
    return {
        "target": target,
        "subsets": len(sums),
        "distinct": len(set(sums)),
        "possible": target in sums,
        "first_rejection": first,
    }


def _tetrahedron(odd):
    edges = list(combinations(range(4), 2))
    for v in range(4):
        incident = [i for i, e in enumerate(edges, 1) if v in e]
        for values in product(range(2), repeat=3):
            if sum(values) % 2 != (odd and v == 0):
                yield frozenset(
                    -x if b else x for x, b in zip(incident, values, strict=True)
                )


def _refute(clauses, width):
    if any(len(c) > width for c in clauses):
        raise ValueError("input exceeds resolution width")
    known = set(clauses)
    queue = list(clauses)
    seen = []
    while queue:
        clause = queue.pop()
        if not clause:
            return True
        for other in seen:
            pivots = [x for x in clause if -x in other]
            # With two complementary pairs every resolvent is tautological.
            if len(pivots) == 1:
                x = pivots[0]
                new = (clause | other) - {x, -x}
                if len(new) <= width and new not in known:
                    queue.append(new)
                    known.add(new)
        seen.append(clause)
    return False


def resolution():
    solutions, refuted = [], []
    for odd in (True, False):
        clauses = list(_tetrahedron(odd))
        _check(len(clauses), 16)
        models = sum(
            all(any(bits[abs(x) - 1] == (x > 0) for x in c) for c in clauses)
            for bits in product(range(2), repeat=6)
        )
        solutions.append(models)
        refuted.append([_refute(clauses, width) for width in (3, 4)])
    _check((solutions, refuted), ([0, 8], [[False, True], [False, False]]))
    return {"models": solutions, "refuted_width_3_and_4": refuted}


EXPERIMENTS = {
    "coloring": coloring,
    "cycle": cycle,
    "clique": clique,
    "subset": subset,
    "resolution": resolution,
}
