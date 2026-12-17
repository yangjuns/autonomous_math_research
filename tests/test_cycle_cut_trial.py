"""Cross-check the cut search and Hamiltonian counts by independent methods."""

import unittest
from itertools import combinations

from tools import cycle_cut_trial as trial


def brute_cuts(n, edges):
    out = []
    for size in range(1, 6):
        count = 0
        for remaining in combinations(edges, max(0, len(edges) - size)):
            if size > len(edges):
                break
            graph = trial._graph(n, remaining)
            reached = {0}
            queue = [0]
            for v in queue:
                for u in graph[v] - reached:
                    queue.append(u)
                    reached.add(u)
            count += len(reached) < n
        out.append(count)
    return out


def complements(graph, left):
    # In a cubic graph every tour leaves exactly a perfect matching unused.
    if not left:
        seen = {0}
        queue = [0]
        for v in queue:
            for u in graph[v] - seen:
                seen.add(u)
                queue.append(u)
        return int(len(seen) == len(graph))
    count = 0
    u = min(left)
    for v in graph[u] & left:
        graph[u].remove(v)
        graph[v].remove(u)
        count += complements(graph, left - {u, v})
        graph[u].add(v)
        graph[v].add(u)
    return count


class CycleCutTests(unittest.TestCase):
    def test_cut_control(self):
        edges = list(combinations(range(5), 2))
        for length in range(4, 11):
            graph = edges[:length]
            self.assertEqual(trial.disconnections(5, graph), brute_cuts(5, graph))
        with self.assertRaises(ValueError):
            trial.disconnections(5, edges[:3])

    def test_witness(self):
        rows = trial.trial()
        self.assertEqual([r["step"] for r in rows], [2, 3])
        for row, tours, five in zip(rows, (0, 22), (10538, 10527)):
            edges = trial.ring_pair(row["step"])
            g = trial._graph(22, edges)
            self.assertEqual(row["disconnected"], [0, 0, 22, 693, five])
            self.assertEqual(row["oriented_tours"], tours)
            self.assertEqual(2 * complements(g, set(range(22))), tours)
