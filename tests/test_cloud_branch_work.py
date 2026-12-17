"""Offline controls for the two-edge experiment. No real VM calls."""

import json
import subprocess
import sys
import unittest
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from tools import cloud_branch_work as work


K33 = [(i, j) for i in range(3) for j in range(3, 6)]
GRAPH = next(work.base.samples(12))


class BranchTests(unittest.TestCase):
    def test_bitmaps_match_set_check(self):
        for n in (6, 8, 10):
            edges = next(work.base.samples(n))
            for i, j in combinations(range(len(edges)), 2):
                rest = [e for k, e in enumerate(edges) if k not in (i, j)]
                if work.controls(n, edges, (i, j)) is None:
                    continue
                for width in (3, 4, 5):
                    expected = work.base.check_labels(n, rest, width)
                    actual = work.closure(n, rest, width)
                    self.assertEqual(actual, "full" if expected is None else expected)
                    self.assertEqual(work.check_labels(n, rest, width), expected)

    def test_single_edge_witness_fails_pair(self):
        edges = sorted({
            tuple(sorted((i, (i + a) % 24)))
            for i in range(24) for a in (1, (12, 7, -7)[i % 3])
        })
        counts = []
        for i in range(len(edges)):
            rest = edges[:i] + edges[i + 1 :]
            result = work.closure(24, rest, 7)
            self.assertIsInstance(result, set)
            counts.append(len(result))
        self.assertEqual((min(counts), max(counts)), (2258, 2277))
        self.assertEqual(work.closure(24, edges[1:5] + edges[6:], 7), "full")
        rest = edges[2:]
        self.assertEqual(work.check_labels(24, rest, 7), work.base.check_labels(24, rest, 7))

    def test_full_and_resource_limit_are_distinct(self):
        self.assertEqual(work.closure(6, K33[2:], 4), "full")
        with patch.object(work, "MAX_LABELS", 6):
            self.assertEqual(work.closure(6, K33[2:], 4), "limit")

    def test_bridge_cut(self):
        self.assertIsNone(work.controls(4, [(0, 1), (1, 2), (2, 3)], (0, 1)))

    def test_all_controls_and_each_pair_required(self):
        with patch.object(work, "ORDERS", (12,)), patch.object(work, "WIDTH", 3):
            result = json.loads(json.dumps(work.investigate(GRAPH)))
            self.assertTrue(work.verify(result))
            self.assertEqual(result["pairs"], 153)
            self.assertLess(len(json.dumps(result)), 1000)
            for change in (
                {"pairs": 152},
                {"digest": "0" * 64},
                {"edges": result["edges"][:-1] + [[0, 1]]},
                {"edges": result["edges"][:-1] + [[False, 3]]},
                {"edges": result["edges"][:-1] + [[1, 3]]},
                {"status": "inconclusive"},
            ):
                self.assertFalse(work.verify(dict(result, **change)))
            with patch.object(work, "controls", return_value=(0, 0, 0, 0)):
                self.assertFalse(work.verify(result))
        self.assertFalse(work.verify(result))

    def test_pool(self):
        with (
            patch.object(work, "ORDERS", (12,)),
            patch.object(work, "WORKERS", 2),
            patch.object(work.base, "samples", return_value=[GRAPH]),
        ):
            self.assertEqual(work.search()["skipped"]["full"], 1)
            with patch.object(work, "WIDTH", 3):
                self.assertTrue(work.verify(work.search()))

    def test_vm_import_isolated(self):
        path = Path(work.__file__).resolve()
        subprocess.run(
            [
                sys.executable, "-I", "-B", "-c",
                "import runpy,sys; assert runpy.run_path(sys.argv[1])['WORKERS']==30",
                str(path),
            ],
            cwd=path.parent,
            check=True,
        )
