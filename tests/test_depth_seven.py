"""Run the sharded finite proof and the matching example in DEPTH_SEVEN.md."""

import os
import subprocess
import tempfile
import unittest
from itertools import product
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from lab import sat

ROOT = Path(__file__).resolve().parents[1]
LEANC = ROOT / ".tools/lean-4.19.0-linux/bin/leanc"


def verify(binary, workers):
    """Partition by prefix ordinal, then reconcile every disjoint shard."""
    def shard(i):
        output = subprocess.check_output(
            [binary, str(i), str(workers)], text=True, timeout=90
        )
        counts = tuple(map(int, output.split()))
        if len(counts) != 6 or counts[0] != len(range(i, 67, workers)) or counts[-1]:
            raise AssertionError((i, counts))
        return counts

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return tuple(map(sum, zip(*pool.map(shard, range(workers)), strict=True)))


class DepthSeven(unittest.TestCase):
    @unittest.skipUnless(LEANC.is_file(), "local Lean compiler needed")
    def test_all_prefixes(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "depth_seven"
            subprocess.run(
                [LEANC, "-O3", "-march=native", "-Wall", "-Wextra",
                 ROOT / "tools/depth_seven.c", "-o", binary],
                check=True, timeout=60,
            )
            self.assertEqual(
                verify(binary, min(6, os.cpu_count() or 1)),
                (67, 1, 12053, 21147, 6368782, 0),
            )

    def test_matching_example(self):
        guards = [(1, 2), (1, -2), (-1, 3), (-1, -3)] * 5
        formula = [
            [x, y, 3 * i + 4, 3 * i + 5, 3 * i + 6]
            for i, (x, y) in enumerate(guards)
        ]
        # After fixing which shared variables are used, private requirements
        # add exactly because the private triples are pairwise disjoint.
        self.assertEqual(len(sat.variables(formula)), 63)
        costs = []
        for bits in product((0, 1), repeat=3):
            chosen = {i + 1 for i, bit in enumerate(bits) if bit}
            costs.append(len(chosen) + sum(
                3 - len(chosen.intersection(map(abs, c))) for c in formula
            ))
        self.assertEqual(min(costs), 23)
        for root, sign in product((-1, 1), repeat=2):
            second = sign * (2 if root == -1 else 3)
            residual = sat.restrict(sat.restrict(formula, root), second)
            self.assertEqual(len(residual), 5)
            self.assertEqual(len(sat.variables(residual)), 15)
            self.assertEqual(sat.adaptive(residual)[0], 5)
            # Any path for this assignment needs at least 3-j private
            # queries per surviving clause if j guard variables are used.
            self.assertEqual(min(j + len(residual) * (3 - j) for j in range(3)), 7)
