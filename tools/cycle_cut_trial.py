"""Compare Hamiltonicity with all disconnection counts through five deletions."""

import json
from collections import Counter, defaultdict
from itertools import combinations

from tools.branch_experiments import _graph, _tours


def ring_pair(step):
    n = 11
    return (
        [(i, (i + 1) % n) for i in range(n)]
        + [(i, n + i) for i in range(n)]
        + [(n + i, n + (i + step) % n) for i in range(n)]
    )


def disconnections(n, edges):
    """Count disconnected deletion sets of each size 1..5, without double counts."""
    # Give each non-tree edge its own bit. The label of a tree edge records
    # which fundamental cycles use it, via a bottom-up XOR on subtrees.
    adj = [[] for _ in range(n)]
    for i, (u, v) in enumerate(edges):
        adj[u].append((v, i))
        adj[v].append((u, i))
    order = [0]
    parents = {0: None}
    tree = set()
    for u in order:
        for v, i in adj[u]:
            if v not in parents:
                parents[v] = (u, i)
                order.append(v)
                tree.add(i)
    if len(order) != n:
        raise ValueError("expected a connected graph")
    labels = [0] * len(edges)
    parity = [0] * n
    for i, (u, v) in enumerate(edges):
        if i not in tree:
            labels[i] = 1 << i
            parity[u] ^= labels[i]
            parity[v] ^= labels[i]
    for v in reversed(order[1:]):
        u, i = parents[v]
        labels[i] = parity[v]
        parity[u] ^= parity[v]

    # Every nonempty cut of size <=5 splits into <=2 and <=3 edges
    # with equal labels. Include all supersets through size five.
    indices = range(len(edges))
    small = defaultdict(list)
    cuts = set()
    for size in range(4):
        for part in combinations(indices, size):
            label = 0
            for i in part:
                label ^= labels[i]
            if size <= 2:
                small[label].append(frozenset(part))
            for other in small.get(label, ()):
                if size and other.isdisjoint(part):
                    cuts.add(other.union(part))
    counts = []
    for size in range(1, 6):
        deleted = set()
        for cut in cuts:
            if len(cut) <= size:
                for extra in combinations(set(indices) - cut, size - len(cut)):
                    deleted.add(cut.union(extra))
        counts.append(len(deleted))
    return counts


def trial():
    rows = []
    for step, tours, five in ((2, 0, 10538), (3, 22, 10527)):
        edges = ring_pair(step)
        graph = _graph(22, edges)
        common = Counter(len(a & b) for a, b in combinations(graph, 2))
        if set(map(len, graph)) != {3} or common != {0: 165, 1: 66}:
            raise AssertionError("different local statistics")
        rows.append(
            {
                "step": step,
                "oriented_tours": _tours(graph),
                "disconnected": disconnections(22, edges),
            }
        )
        if rows[-1]["oriented_tours"] != tours or rows[-1]["disconnected"] != [
            0,
            0,
            22,
            693,
            five,
        ]:
            raise AssertionError("cycle or cut counts changed")
    return rows


if __name__ == "__main__":
    print(json.dumps(trial()))
