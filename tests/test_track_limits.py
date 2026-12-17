"""Independent finite checks of witnesses and limits for the new four-question trial."""

import subprocess
import tempfile
import unittest
from itertools import product
from pathlib import Path

from lab.isolate import LEAN
from tools.track_checks import exact_two, hard_sat
from width_five import block, faces


def compatible_centers(required):
    """Can at least required guards be tight, ignoring all non-tight ones?"""
    events = block(5)[0][80:]
    choices = []
    for _, cube in faces(5, 2):
        local = [j for j, e in enumerate(events) if not e & ~cube]
        mask = sum(1 << j for j in local)
        row = []
        for x in range(32):
            if cube >> x & 1:
                star = sum(1 << j for j in local if events[j] >> x & 1)
                row.append((star, mask ^ star))
        choices.append(row)

    def visit(left, yes, no, need):
        if not need:
            return True
        if len(left) < need:
            return False

        def allowed(i):
            return [(a, b) for a, b in choices[i] if not (a & no or b & yes)]

        i, options = min(((j, allowed(j)) for j in left), key=lambda pair: len(pair[1]))
        rest = left - {i}
        return any(visit(rest, yes | a, no | b, need - 1) for a, b in options) or visit(
            rest, yes, no, need
        )

    # Coordinate permutations and bit flips can move one selected guard
    # and its center to the first guard and the all-zero point.
    yes, no = choices[0][0]
    return visit(set(range(1, 40)), yes, no, required - 1)


class TrackLimits(unittest.TestCase):
    def test_sat_witnesses(self):
        core = [list(row) for row in product((6, -6), (7, -7), (8, -8))]
        fixed = core + [[1, 6, 7], [2, 6, -7], [3, -6, 7], [4, -6, -7], [5, 6, 8]]
        frequent = [
            [6, 7, 8],
            [6, 7, -8],
            [6, -7, 8],
            [-6, -7, 8],
            [1, 2, -5],
            [-1, 3, 5],
            [1, 4, 5],
            [2, -3, -4],
            [-1, -2, 5],
            [-5, -7, -8],
            [-1, 3, -4],
            [3, -6, -8],
            [1, 3, -4],
            [-2, -6, 7],
            [1, 3, 4],
            [-3, 4, 5],
            [-5, -6, -8],
            [5, 6, 8],
            [2, 3, 7],
            [1, 5, -7],
            [3, -6, 7],
            [-1, 7, 8],
            [1, -2, 4],
            [-2, 5, -6],
            [-1, -4, -8],
            [3, -4, -7],
        ]
        for rows, policy, count in ((fixed, False, 64), (frequent, True, 12)):
            result = hard_sat(rows, policy)
            self.assertTrue(result["passed"])
            self.assertEqual(result["splits"], count)

    def test_full_consistency(self):
        self.assertTrue(compatible_centers(32))
        self.assertFalse(compatible_centers(33))

    def test_exact_two(self):
        witness = [
            ["xor", 1, 2],
            ["xor", 1, 3],
            ["xor", 2, 4],
            ["or", 5, 6],
            ["xor", 6, 7],
            ["and", 8, -9],
        ]
        self.assertTrue(exact_two(witness)["improved"])
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "exact_two"
            source = Path(__file__).resolve().parents[1] / "tools/exact_two.c"
            subprocess.run(
                [LEAN / "bin/leanc", "-O3", "-Wall", source, "-o", binary], check=True
            )
            output = subprocess.check_output([binary, "0", "1"], timeout=30)
            self.assertEqual(list(map(int, output.split())), [30, 1314, 79218, 6336624])
