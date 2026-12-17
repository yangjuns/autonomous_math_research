"""Short offline probes for both sides of the cut-closure check."""

import json
import unittest
from unittest.mock import patch

from tools import cloud_work as work


class CloudWorkTests(unittest.TestCase):
    def test_known_width_transition(self):
        k33 = [(i, j) for i in range(3) for j in range(3, 6)]
        tetrahedron = [(i, j) for i in range(4) for j in range(i)]
        for n, edges, minimum in [(4, tetrahedron, 4), (6, k33, 5)]:
            labels = work.closure(n, edges, minimum - 1)
            self.assertTrue(labels)
            self.assertEqual(labels, work.check_labels(n, edges, minimum - 1))
            self.assertIsNone(work.closure(n, edges, minimum))
            self.assertIsNone(work.check_labels(n, edges, minimum))

    def test_dedup(self):
        graphs = list(work.samples(16, 15))
        keys = {work.profile(16, edges) for edges in graphs}
        self.assertEqual(len(keys), 15)
        for edges in graphs:
            shuffled = [(15 - v, 15 - u) for u, v in reversed(edges)]
            self.assertEqual(work.profile(16, edges), work.profile(16, shuffled))

    def test_sample_and_tampering(self):
        # Use a small positive control. Do not run the actual VM campaign.
        with patch.object(work, "WIDTH", 6):
            ring = [(i, i + 1) for i in range(17)] + [(0, 17)]
            chords = [
                (0, 12),
                (1, 15),
                (2, 11),
                (3, 7),
                (4, 10),
                (5, 13),
                (6, 17),
                (8, 16),
                (9, 14),
            ]
            result = work.investigate(ring + chords)
            self.assertIsNotNone(result)
            self.assertLess(len(json.dumps(result)), 4000)
            self.assertTrue(work.verify(json.loads(json.dumps(result))))
            for edit in [
                {"status": "inconclusive"},
                {"labels": 0},
                {"digest": "invalid"},
                {"even_model": 1},
                {"width": 7},
                {"n": 16},
                {"edges": result["edges"][:-1]},
                {"edges": [[0, True]] * 27},
                {"edges": [[0, 1]] * 27},
            ]:
                self.assertFalse(work.verify(dict(result, **edit)))
        self.assertFalse(work.verify(result))
        for value in (None, {}, [], "found", {"status": "inconclusive"}):
            self.assertFalse(work.verify(value))

    def test_worker_pool_stops(self):
        with (
            patch.object(work, "ORDERS", (6,)),
            patch.object(work, "WORKERS", 2),
            patch.object(
                work,
                "samples",
                return_value=[[(i, j) for i in range(3) for j in range(3, 6)]],
            ),
        ):
            self.assertEqual(work.search(), {"status": "inconclusive", "checked": 1})
            with patch.object(work, "WIDTH", 4):
                self.assertTrue(work.verify(work.search()))


if __name__ == "__main__":
    unittest.main()
