"""Certificates for spectra of the two 16-vertex graphs after vertex deletions."""

import json
from collections import Counter
from itertools import combinations

from tools.branch_experiments import clique


def graphs():
    vertices = range(16)
    grid, torus = [], []
    for v in vertices:
        x, y = divmod(v, 4)
        grid.append({u for u in vertices if u != v and (u // 4 == x or u % 4 == y)})
        torus.append({4 * ((x + i) % 4) + (y + j) % 4
                      for i, j in ((1, 0), (0, 1), (1, 1), (-1, 0), (0, -1), (-1, -1))})
    return grid, torus


def check():
    control = clique()
    profiles = []
    for graph in graphs():
        for i, a in enumerate(graph):
            for j, b in enumerate(graph):
                if (i in b) != (j in a) or i in a or len(a & b) != 2 + 4 * (i == j):
                    raise AssertionError("expected a simple graph with A² = 4I + 2J")
        rows = []
        for size in range(5):
            counts = Counter(sum(v in graph[u] for u, v in combinations(group, 2))
                             for group in combinations(range(16), size))
            rows.append([counts[m] for m in range(size * (size - 1) // 2 + 1)])
        profiles.append(rows)
    if profiles[0][:4] != profiles[1][:4] or [p[4][6] for p in profiles] != control["four_cliques"]:
        raise AssertionError("unexpected deletion profile")
    return {"spectrum": [[6, 1], [2, 6], [-2, 9]], "induced_edge_counts": profiles}


if __name__ == "__main__":
    print(json.dumps(check()))
