"""Local checks of the two-party SAT construction in docs/PROPOSAL_LOWER.md."""

from collections import Counter
from itertools import count, product

from tools.three_sat import decide


def _block(bit, literals, s, b, c, d, e):
    x, y, z, u, v, w = literals
    return [
        (x, s, b),
        (y if bit else -y, -b, c),
        (z, -c, s),
        (u, -s, d),
        (v, -d, e),
        (w, -e, -s),
    ]


def _implies(u, v, t, w):
    return [(-u, v, t), (-u, -t, w), (v, -t, -w)]


def _instance(n, a, b):
    ids = count(12 * n + 1)
    left, right = [], []
    port = next(ids)
    for side, word, sign in [(left, a, 1), (right, b, -1)]:
        for i in range(n):
            offset = 12 * i + (0 if sign == 1 else 6)
            xs = list(range(offset + 1, offset + 7))
            new = next(ids)
            side.extend(
                _block(
                    word >> i & 1,
                    [sign * x for x in xs],
                    next(ids),
                    next(ids),
                    new,
                    port,
                    next(ids),
                )
            )
            port = new
            for x in xs:
                successor = x + 1 if x % 12 else x - 11
                side.extend(_implies(x, successor, next(ids), next(ids)))
    return left, right


def _require(condition):
    if not condition:
        raise AssertionError("communication certificate failed")


def _local_tables():
    def sat(f, values):
        return all(
            any(values[abs(lit) - 1] == (lit > 0) for lit in clause) for clause in f
        )

    for bit, x in product(range(2), repeat=2):
        block = _block(bit, [1] * 6, 2, 3, 4, 5, 6)
        extensions = [
            bits for bits in product(range(2), repeat=5) if sat(block, (x, *bits))
        ]
        _require(bool(extensions) == (not bit or bool(x)))
        if extensions:
            _require(any(c == d == 0 for _, _, c, d, _ in extensions))
    for u, v in product(range(2), repeat=2):
        feasible = any(
            sat(_implies(1, 2, 3, 4), (u, v, t, w))
            for t, w in product(range(2), repeat=2)
        )
        _require(feasible == (u <= v))


def _structure(variables, clauses, formula):
    supports = {frozenset(map(abs, clause)) for clause in formula}
    _require(
        len(supports) == len(formula) == clauses and all(len(s) == 3 for s in supports)
    )
    counts = Counter(lit for clause in formula for lit in clause)
    _require(len(counts) == 2 * variables)
    _require(
        all(counts[-lit] and counts[-lit] + freq <= 5 for lit, freq in counts.items())
    )
    seen = {1}
    while supports:
        incident = {edge for edge in supports if seen & edge}
        _require(incident)
        seen.update(*incident)
        supports -= incident


def _cube_instance(k, word, edges):
    n = 1 << k
    ids = count(1)
    rings = [[] for _ in range(n)]
    formula = []

    def copy_for(i):
        x = next(ids)
        rings[i].append(x)
        return x

    port = next(ids)
    for i in range(n):
        new = next(ids)
        formula.extend(
            _block(
                word >> i & 1,
                [copy_for(i) for _ in range(6)],
                next(ids),
                next(ids),
                new,
                port,
                next(ids),
            )
        )
        port = new
    for u, v in edges:
        x, y, t, w = -copy_for(u), -copy_for(v), next(ids), next(ids)
        formula.extend([(x, y, t), (-copy_for(u), -t, w), (-copy_for(v), -t, -w)])
    for ring in rings:
        for x, y in zip(ring, ring[1:] + ring[:1]):
            formula.extend(_implies(x, y, next(ids), next(ids)))
    # Branch on adjacent copies before the auxiliary variables.
    order = [x for ring in rings for x in ring]
    variables = set(range(1, next(ids)))
    order.extend(sorted(variables.difference(order)))
    rename = {v: i for i, v in enumerate(order, 1)}
    return [
        tuple(rename[x] if x > 0 else -rename[-x] for x in clause) for clause in formula
    ]


def _cube_checks(k):
    n = 1 << k
    edges = [(i, i ^ (1 << j)) for i in range(n) for j in range(k) if not (i >> j & 1)]
    neighbors = [
        {v for u, v in edges if u == i} | {u for u, v in edges if v == i}
        for i in range(n)
    ]
    cuts, sizes = [], []
    for word in range(1 << n):
        selected = {i for i in range(n) if word >> i & 1}
        if k <= 2:
            formula = _cube_instance(k, word, edges)
            _structure((22 + 7 * k) * n + 1, (48 + 15 * k) * n // 2, formula)
            _require(
                decide(formula)["sat"] == all(not {u, v} <= selected for u, v in edges)
            )
        if n <= 3 * len(selected) <= 2 * n:
            crossing = [(u, v) for u, v in edges if (u in selected) != (v in selected)]
            cuts.append(len(crossing))
            matched = set()
            for u, v in crossing:
                if not matched & (neighbors[u] | neighbors[v]):
                    matched.update((u, v))
            _require(sum({u, v} <= matched for u, v in edges) == len(matched) // 2)
            sizes.append(len(matched) // 2)
    _require(9 * min(cuts) >= 2 * n and 9 * k * k * min(sizes) >= n)
    return {
        "k": k,
        "cuts": len(cuts),
        "min_crossing": min(cuts),
        "min_greedy": min(sizes),
        "sat_checks": 1 << n if k <= 2 else 0,
    }


def communication():
    """Check both gadgets, all inputs at n=1,2,3 and a larger structure."""
    _local_tables()
    sizes = []
    for n in (1, 2, 3):
        words = range(1 << n)
        first = [_instance(n, a, 0)[0] for a in words]
        second = [_instance(n, 0, b)[1] for b in words]
        _require(all(decide(f)["sat"] for f in first + second))
        satisfiable = 0
        for a, b in product(words, repeat=2):
            formula = first[a] + second[b]
            _structure(44 * n + 1, 48 * n, formula)
            ok = decide(formula)["sat"]
            _require(ok == (a & b == 0))
            satisfiable += ok
        _require(satisfiable == 3**n)
        sizes.append(
            {"n": n, "pairs": 4**n, "sat": satisfiable, "unsat": 4**n - satisfiable}
        )
    left, right = _instance(32, 0x55FF5555, 0xAAAAFFAA)
    _structure(44 * 32 + 1, 48 * 32, left + right)
    return {
        "exhaustive": sizes,
        "structure_only_n": 32,
        "cubes": [_cube_checks(k) for k in (1, 2, 3)],
    }


if __name__ == "__main__":
    print(communication())
