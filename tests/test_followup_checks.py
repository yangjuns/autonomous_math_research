"""Cross-check the local research fixtures and the width-five speedup."""

import unittest

from tests import test_width_consistency as width
from tools import grid_cut_dp, parity_prequeries, projection_orders, resolution_grid


class FollowupChecks(unittest.TestCase):
    def test_exact_ordered_representatives(self):
        demands = width.block(5)[1]
        unpruned = width.independent_rows(demands, minimum=4)
        self.assertEqual(len(unpruned), 138848)
        self.assertEqual(width.projection_rows(), list(width.representatives(unpruned)))

    def test_grid_independent_cut_check(self):
        cuts = grid_cut_dp.minima(5)
        self.assertEqual(min(cuts[i] for i in range(1, 26)), 3)
        report = resolution_grid.check()
        self.assertEqual(
            report["balanced_cut_lower"], min(cuts[i] for i in range(17, 26))
        )
        self.assertEqual(report["branches"], 11100)
        self.assertEqual(report["even_models_per_branch"], 1 << 24)

    def test_path_gadgets(self):
        result = projection_orders.check()
        self.assertEqual(
            (result["fibers"], result["rejected"], result["pair_mixes"]),
            (256, 108, 112),
        )
        self.assertEqual(result["auxiliary"], {"extendible": 49, "change_lists": 4164})

    def test_prequeries(self):
        result = parity_prequeries.check()
        self.assertEqual(result["balanced_cuts"], [2, 6, 182, 51766])
        self.assertEqual(
            result["max_support_masses"], ["625/4096", "71/256", "223/512"]
        )
