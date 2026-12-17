"""Sufficient certificates for excluding width-five formulas from a ratio search."""

from itertools import combinations, product

from lab import sat

# Each bit represents one complete assignment. A column per color.
COLUMNS = {
    1: (1,),
    2: (3, 5),
    3: (3, 5, 9),
    4: (3, 5, 9, 17),
    10: tuple(1 + (1 << i) + (1 << j) for i, j in combinations(range(1, 6), 2)),
}
ROWS = {1: 2, 2: 4, 3: 4, 4: 5, 10: 6}


def interaction(clauses):
    f = sat.canonical(clauses)
    if any(len(c) > 5 for c in f):
        raise ValueError("width at most five required")
    signs = {v for c in f if len(c) >= 4 for v in c}
    mixed = {v for v in signs if v > 0 and -v in signs}
    graph = {v: set() for v in mixed}
    for c in f:
        if len(c) == 5:
            for x, y in combinations(mixed.intersection(map(abs, c)), 2):
                graph[x].add(y)
                graph[y].add(x)
    return signs, graph


def certificate(clauses, colors=None):
    """Return complete assignments as signed literals, or None on heuristic failure.

    A negative result never certifies a lower bound on the chromatic number.
    """
    f = sat.canonical(clauses)
    signs, graph = interaction(f)
    if colors is None:
        colors = {}
        for v in sorted(graph, key=lambda x: (-len(graph[x]), x)):
            taken = {colors[u] for u in graph[v] if u in colors}
            colors[v] = next(i for i in range(len(taken) + 1) if i not in taken)
    if set(colors) != set(graph) or any(
        colors[v] == colors[w] for v in graph for w in graph[v]
    ):
        raise ValueError("invalid coloring")
    palette = list(dict.fromkeys(colors.values()))
    if len(palette) > 10:
        return None
    if len(palette) == 5:
        labels = {c: i for i, c in enumerate(palette, 1)}
        normalized = {v: labels[c] for v, c in colors.items()}
        rows = _five_rows(f, signs, normalized)
        if rows is not None:
            return rows
    key = next((k for k in COLUMNS if k >= len(palette)), None)
    codes = dict(zip(palette, COLUMNS[key], strict=False))
    bits = {v: codes[c] for v, c in colors.items()}
    xs = sat.variables(f)
    return [
        tuple(v if (bits[v] >> i & 1 if v in bits else -v in signs) else -v for v in xs)
        for i in range(ROWS[key] if palette else 1)
    ]


def covers(clauses, rows):
    """Independent check of every signed guard, including singletons."""
    f = sat.canonical(clauses)
    vs = sat.variables(f)
    rows = [set(row) for row in rows]
    return all(sorted(map(abs, r)) == vs for r in rows) and all(
        any(r.isdisjoint(guard) for r in rows)
        for c in f
        if len(c) >= 3
        for guard in combinations(c, len(c) - 3)
    )


# A positive color denotes the value 1, a negative color the value 0.
PAIRS = tuple(
    frozenset((x, y))
    for i, j in combinations(range(1, 6), 2)
    for x, y in product((i, -i), (j, -j))
)


def five_color_columns(missing, *, shared_only=False):
    """Five-row columns indexed by color, or None if no such array exists.

    Supply the signed pairs that do NOT need coverage. Every column must
    have both values. shared_only restricts the test to the original
    shared-literal construction, for which failure is inconclusive.
    """
    gaps = {frozenset(pair) for pair in missing}
    if not gaps.issubset(PAIRS):
        raise ValueError("expected pairs of distinct signed colors 1 through 5")
    for first, second in combinations(gaps, 2):
        used = {abs(x) for x in first | second}
        if len(used) == 3 and first & second:
            # One common signed color. Only its two joint-1 entries fail.
            (center,) = first & second
            colors = [center, *(first - second), *(second - first)]
            masks = (6, 9, 17, 3, 5)
        elif not shared_only and len(used) == 4:
            # Two disjoint pairs of colors, each missing its joint-1 entry.
            colors = [*first, *second]
            masks = (3, 12, 5, 10, 9)
        elif not shared_only and len(used) == 2 and not first & second:
            # Duplicate the first column. The two unequal entries fail.
            x, y = first
            colors = [x, -y]
            masks = (3, 3, 5, 9, 17)
        else:
            continue
        colors.extend(i for i in range(1, 6) if i not in used)
        return {
            abs(c): mask if c > 0 else mask ^ 31
            for c, mask in zip(colors, masks, strict=True)
        }
    return None


def _five_rows(f, signs, colors, *, shared_only=False):
    missing = set(PAIRS)
    for clause in f:
        if len(clause) == 5:
            # Project the values needed to falsify these literals.
            values = [
                colors[abs(x)] * (-1 if x > 0 else 1)
                for x in clause
                if abs(x) in colors
            ]
            missing.difference_update(map(frozenset, combinations(values, 2)))
    codes = five_color_columns(missing, shared_only=shared_only)
    if codes is None:
        return None
    xs = sat.variables(f)
    rows = []
    for t in range(5):
        row = []
        for v in xs:
            bit = (codes[colors[v]] >> t & 1) if v in colors else -v in signs
            row.append(v if bit else -v)
        rows.append(tuple(row))
    if not covers(f, rows):
        raise AssertionError("signed projection failed")
    return rows


def five_color_certificate(clauses, colors, *, exact=False):
    """Try five rows. Pass exact=True for the complete fixed-color test.

    By default retain the original shared-literal filter for comparison.
    The general certificate() function automatically uses the exact test.
    """
    f = sat.canonical(clauses)
    signs, graph = interaction(f)
    if (
        set(colors) != set(graph)
        or set(colors.values()) != set(range(1, 6))
        or any(colors[v] == colors[w] for v in graph for w in graph[v])
    ):
        raise ValueError("expected a proper coloring using 1 through 5")
    return _five_rows(f, signs, colors, shared_only=not exact)
