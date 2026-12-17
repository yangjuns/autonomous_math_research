"""Compare the indexed packing with direct set operations in template order."""

import unittest
from collections import defaultdict

from tests.test_width_packing import packing
from width_five import block


def direct(demands, omitted):
    used = set()
    pairs, triples = [], []
    for _, demand in demands:
        if any(i < 80 and i not in omitted for i in demand):
            continue
        remaining = set(demand) - omitted
        if not remaining:
            return 320
        if len(remaining) == 1:
            used.update(remaining)
        elif len(remaining) == 2:
            pairs.append(remaining)
        else:
            triples.append(remaining)

    graph = defaultdict(set)
    for pair in pairs:
        if used.isdisjoint(pair):
            x, y = pair
            graph[x].add(y)
            graph[y].add(x)

    def rank(vertex):
        return len(graph[vertex]), vertex

    score = len(used)
    while graph:
        x = min(graph, key=rank)
        y = min(graph[x], key=rank)
        for vertex in (x, y):
            used.add(vertex)
            for other in graph.pop(vertex, ()):
                graph[other].remove(vertex)
                if not graph[other]:
                    del graph[other]
        score += 1
    for triple in triples:
        if used.isdisjoint(triple):
            used.update(triple)
            score += 1
    return score


class PackingIndex(unittest.TestCase):
    def test_reuse_and_replacement(self):
        demands = block(5)[1]
        bound = packing(demands)
        base = {0, 3, 5, 6}
        cases = [set(), base, base | {16}, base | {16, 32}, base, {79}, base]
        for length in (2, 3):
            cases.append(next(set(edge) for _, edge in demands
                              if len(edge) == length and edge[-1] < 80))
        for omitted in cases:
            with self.subTest(omitted=omitted):
                self.assertEqual(bound(omitted), direct(demands, omitted))
