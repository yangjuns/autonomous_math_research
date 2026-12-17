"""Independent finite checks for docs/GUARD_EXACT.md."""

import unittest
from itertools import combinations

import width_five
from tools.guard_cover import (
    certificate,
    covers,
    five_color_certificate,
    five_color_columns,
)


class FiveColorProjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Use the witness generator's Boolean cube, independent of the templates.
        faces = list(width_five.faces(5, 2))
        cls.guards = [guard for guard, _ in faces]
        cls.values = [(-x, -y) for x, y in cls.guards]
        masks = [
            sum(1 << j for j, (_, face) in enumerate(faces) if face >> i & 1)
            for i in range(32)
        ]
        cls.gaps = [
            ((1 << 40) - 1) ^ (a | b | c | d | e)
            for a, b, c, d, e in combinations(masks, 5)
        ]
        cls.optimal = {g for g in cls.gaps if g.bit_count() == 2}

    def test_all_arrays(self):
        self.assertEqual(len(self.gaps), 201376)
        self.assertEqual(len(self.optimal), 500)
        # Every five-row array misses one of the 500 pairs of conditions.
        # This includes arrays with a constant column. Repeated rows can
        # always be replaced by fresh assignments without losing coverage.
        neighbors = [
            sum(g ^ (1 << j) for g in self.optimal if g >> j & 1) for j in range(40)
        ]
        for gap in self.gaps:
            rest = gap
            while rest:
                bit = rest & -rest
                if gap & neighbors[bit.bit_length() - 1]:
                    break
                rest ^= bit
            else:
                self.fail(f"array with no two-condition obstruction: {gap}")

    def test_filters_by_number_of_gaps(self):
        expected = [
            (1, 0, 0),
            (40, 0, 0),
            (780, 240, 500),
            (9880, 6880, 9560),
            (91390, 84460, 91330),
        ]
        for n, counts in enumerate(expected):
            total = old = new = 0
            for indices in combinations(range(40), n):
                gaps = [self.values[i] for i in indices]
                total += 1
                old += five_color_columns(gaps, shared_only=True) is not None
                found = five_color_columns(gaps) is not None
                new += found
                self.assertEqual(
                    found,
                    any(
                        (1 << i | 1 << j) in self.optimal
                        for i, j in combinations(indices, 2)
                    ),
                )
                if n == 4 and not found:
                    # Every fifth gap extends one of these 60 cases to a cover.
                    for k in range(40):
                        if k not in indices:
                            self.assertIsNotNone(
                                five_color_columns([*gaps, self.values[k]])
                            )
            self.assertEqual((total, old, new), counts)

    def test_full_clause_certificates(self):
        # The first 5 colors include both signs. Reuse color 1 on variable
        # 9 in four-literal clauses, testing singleton guards on that column.
        colors = {i: i for i in range(1, 6)} | {9: 1}
        relabeled = {v: 10 * c for v, c in colors.items()}
        for gap in self.optimal:
            f = [
                g + (6, -7, 8) for i, g in enumerate(self.guards) if not (gap >> i & 1)
            ]
            f.extend([(9, 6, -7, 8), (-9, 6, -7, 8)])
            rows = five_color_certificate(f, colors, exact=True)
            self.assertEqual(len(rows), 5)
            self.assertTrue(covers(f, rows))
            rows = certificate(f, relabeled)
            self.assertEqual(len(rows), 5)
            self.assertTrue(covers(f, rows))

    def test_boundary(self):
        missing = {(1, 2), (1, -2), (-1, 3), (-1, -3)}
        f = [
            g + (6, -7, 8)
            for g, v in zip(self.guards, self.values, strict=True)
            if v not in missing
        ]
        colors = {i: i for i in range(1, 6)}
        self.assertEqual(len(f), 36)
        self.assertIsNone(five_color_certificate(f, colors, exact=True))
        self.assertEqual(len(certificate(f, colors)), 6)
        self.assertEqual(len(certificate(f[:-1], colors)), 5)
        with self.assertRaises(ValueError):
            five_color_columns([(1, -1)])

    def test_all_boundary_shapes_with_private_triples(self):
        from itertools import permutations

        shapes = set()
        for center, left, right in permutations(range(1, 6), 3):
            missing = {
                frozenset((sign * center, other * neighbor))
                for sign, neighbor in ((1, left), (-1, right))
                for other in (-1, 1)
            }
            shapes.add(frozenset(missing))
            edges = [(i, j) for i, j in self.values if frozenset((i, j)) not in missing]
            self.assertEqual(len(edges), 36)
            formula = [
                (-i, -j, 6 + 3 * t, 7 + 3 * t, 8 + 3 * t)
                for t, (i, j) in enumerate(edges)
            ]
            colors = {i: i for i in range(1, 6)}
            self.assertIsNone(five_color_certificate(formula, colors, exact=True))

            def minimum_required(pairs):
                # Every unsatisfied clause needs three queried variables. All
                # noncore variables are private, so their costs add exactly.
                return min(
                    mask.bit_count()
                    + sum(3 - (mask & pair).bit_count() for pair in pairs)
                    for mask in range(32)
                )

            pairs = [(1 << (abs(i) - 1)) | (1 << (abs(j) - 1)) for i, j in edges]
            self.assertEqual(minimum_required(pairs), 41)
            for row in range(32):
                active = [
                    mask
                    for (i, j), mask in zip(edges, pairs, strict=True)
                    if all(bool(row >> (abs(v) - 1) & 1) == (v > 0) for v in (i, j))
                ]
                self.assertEqual(len(active), 9)
                self.assertEqual(minimum_required(active), 14)
        self.assertEqual(len(shapes), 60)
