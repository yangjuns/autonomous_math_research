"""Run the paired offline benchmark with python3 -m tests.test_circuit_efficiency."""

import unittest
from itertools import combinations
from statistics import median
from time import perf_counter

from tools.circuit_search import INPUTS, canonical, synthesize


def reference(allow_xor):
    """Original exhaustive search without signed-input symmetry reduction."""
    start = frozenset(map(canonical, INPUTS))
    costs = {t: 0 for t in start}
    frontier = {start}
    counts = []
    while len(costs) < 128:
        if not frontier:
            raise RuntimeError("incomplete basis")
        counts.append(len(frontier))
        following = set()
        for state in frontier:
            for a, b in combinations(state, 2):
                outputs = [a & b, a & ~b, ~a & b, a | b]
                if allow_xor:
                    outputs.append(a ^ b)
                for t in outputs:
                    t = canonical(t)
                    if t in state:
                        continue
                    costs.setdefault(t, len(counts))
                    if len(costs) == 128:
                        return [costs[canonical(i)] for i in range(256)], counts
                    following.add(state | {t})
        frontier = following


class CircuitEfficiency(unittest.TestCase):
    def test_exact_costs_and_full_frontiers(self):
        for xor in (False, True):
            with self.subTest(allow_xor=xor):
                self.assertEqual(synthesize(xor), reference(xor))


if __name__ == "__main__":
    timings = {reference: [], synthesize: []}
    for cycle in range(5):
        results = {}
        order = (synthesize, reference) if cycle % 2 else (reference, synthesize)
        for run in order:
            start = perf_counter()
            results[run] = [run(False), run(True)]
            timings[run].append(perf_counter() - start)
        if results[reference] != results[synthesize]:
            raise AssertionError("costs or frontier sizes changed")
    before, after = (median(timings[f]) for f in (reference, synthesize))
    print(
        f"Both bases, five paired runs, median {before:.6f}s to {after:.6f}s "
        f"({before / after:.2f}x)"
    )
