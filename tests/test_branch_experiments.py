"""Independent small controls for the five offline branch experiments."""

import json
import unittest
from itertools import combinations, permutations, product

from tools import branch_experiments as b


class BranchExperiments(unittest.TestCase):
    def test_replay(self):
        expected = {"coloring", "cycle", "clique", "subset", "resolution"}
        self.assertEqual(set(b.EXPERIMENTS), expected)
        for name, experiment in b.EXPERIMENTS.items():
            with self.subTest(name=name):
                result = experiment()
                self.assertEqual(result, json.loads(json.dumps(result)))

    def test_graph_search(self):
        # All labelled simple graphs on four vertices.
        pairs = list(combinations(range(4), 2))
        for bits in range(64):
            edges = [pair for i, pair in enumerate(pairs) if bits >> i & 1]
            graph = b._graph(4, edges)
            colors = [
                choice
                for choice in product(range(3), repeat=4)
                if all(choice[u] != choice[v] for u, v in edges)
            ]
            self.assertEqual(b._colorable(graph), bool(colors))
            for choice in colors:
                self.assertTrue(b._possible(graph, list(enumerate(choice))[:2]))
            tours = sum(
                all(v in graph[u] for u, v in zip((0,) + p, p + (0,)))
                for p in permutations((1, 2, 3))
            )
            self.assertEqual(b._tours(graph), tours)
        self.assertEqual(b._two_edge_cuts(b._graph(4, pairs)), 0)
        square = b._graph(4, [(0, 1), (1, 2), (2, 3), (3, 0)])
        self.assertEqual(b._two_edge_cuts(square), 6)
        self.assertFalse(b._possible(square, [(0, 1), (1, 1)]))

    def test_modular_filter(self):
        exact = 1
        for x in range(29, 37):
            exact |= exact << x
        self.assertFalse(exact >> 106 & 1)
        self.assertEqual(exact.bit_count(), 93)
        for m in range(2, 34):
            residues = {0}
            for x in range(29, 37):
                residues |= {(a + x) % m for a in residues}
            self.assertEqual(106 % m in residues, m < 33)

    def test_resolution(self):
        clauses = list(map(frozenset, [(1, 2), (-1, -2)]))
        self.assertFalse(b._refute(clauses, 2))
        with self.assertRaises(ValueError):
            b._refute(clauses, 1)
        clauses.extend([frozenset([1]), frozenset([2])])
        self.assertTrue(b._refute(clauses, 2))
        for odd in (True, False):
            edges = list(combinations(range(4), 2))
            formula = list(b._tetrahedron(odd))
            for bits in product(range(2), repeat=6):
                parity = [
                    sum(x for e, x in zip(edges, bits) if v in e) % 2 for v in range(4)
                ]
                model = all(
                    any(bits[abs(x) - 1] == (x > 0) for x in c) for c in formula
                )
                self.assertEqual(model, parity == [int(odd), 0, 0, 0])
