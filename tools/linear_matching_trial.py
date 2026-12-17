"""Exact local replay of the cubic linear matching obstruction."""

from itertools import combinations, permutations

EDGES = "000 011 022 103 204 330 440 112 121 231 242 323 344 413 434".split()
SIGNED = (-1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0)
LABELS = "01234"


def check(edges=EDGES, signed=SIGNED):
    """Check all vertex sums and every possible column permutation."""
    if len(edges) != 15 or any(len(e) != 3 or set(e) - set(LABELS) for e in edges):
        raise ValueError("expected 15 triples on three parts of size 5")
    if len(signed) != 15 or any(type(w) is not int for w in signed):
        raise ValueError("expected an integer weight per edge")
    for a, b in combinations(edges, 2):
        if sum(x == y for x, y in zip(a, b)) > 1:
            raise ValueError("two edges share a pair")
    for part in range(3):
        for label in LABELS:
            incident = [w for edge, w in zip(edges, signed) if edge[part] == label]
            if len(incident) != 3 or sum(incident) != 1:
                raise ValueError("wrong degree or signed sum")

    # Linearity makes the symbol uniquely determined by the row and column.
    cells = {(r, c): s for r, c, s in edges}
    candidates = {}
    for columns in permutations(LABELS):
        symbols = "".join(cells.get(rc, "") for rc in zip(LABELS, columns))
        if len(symbols) == len(LABELS):
            if len(set(symbols)) == len(LABELS):
                raise ValueError("perfect matching found")
            candidates["".join(columns)] = symbols
    return {"edges": list(edges), "weight": "1/3", "signed": list(signed),
            "candidates": candidates, "perfect_matchings": 0}


if __name__ == "__main__":
    import json

    print(json.dumps(check(), indent=2))
