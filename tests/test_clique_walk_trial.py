import unittest
from collections import Counter
from itertools import combinations

from tools.clique_walk_trial import check, graphs


def traces(graph, removed):
    vertices = sorted(set(range(16)) - set(removed))
    neighbors = [[j for j, v in enumerate(vertices) if v in graph[u]] for u in vertices]
    n = len(vertices)
    power = [[int(i == j) for j in range(n)] for i in range(n)]
    for _ in range(n):
        power = [[sum(power[k][j] for k in row) for j in range(n)] for row in neighbors]
        yield sum(power[i][i] for i in range(n))


class WalkTests(unittest.TestCase):
    def test_profiles(self):
        a, b = check()["induced_edge_counts"]
        self.assertEqual(a[3], [96, 288, 144, 32])
        self.assertEqual([a[4][6], b[4][6]], [8, 0])

    def test_representatives(self):
        # Translation moves any nonempty deletion set to one containing 0.
        for size in range(4):
            profiles = []
            for graph in graphs():
                if not size:
                    self.assertEqual(list(traces(graph, [])),
                                     [6**i + 6 * 2**i + 9 * (-2)**i for i in range(1, 17)])
                else:
                    profiles.append(Counter(tuple(traces(graph, (0, *s)))
                                            for s in combinations(range(1, 16), size - 1)))
            if size:
                self.assertEqual(*profiles)
