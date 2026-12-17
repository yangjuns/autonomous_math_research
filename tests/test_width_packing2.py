"""Check the 276/53 bound by testing extensions of the largest projection."""

import unittest
from functools import cache
from itertools import combinations

from tests.test_width_lower import LABELS, SQUARES, lift, representatives
from tests.test_width_packing import independent_rows, packing
from width_five import block


def rows_of_four(demands):
    local = {SQUARES.index(g): i for i, g in enumerate(LABELS)}
    forbidden = set()
    for _, edge in demands:
        if all(i in local for i in edge):
            forbidden.add(sum(1 << local[i] for i in edge))
    for choices in combinations(range(32), 4):
        row = sum(1 << i for i in choices)
        if all(row & f != f for f in forbidden):
            yield row


def target(m):
    return 160 - 20 * (30 - m) // 11


def flip(i):
    g = SQUARES[i]
    return SQUARES.index((*g[:-1], -g[-1]))


@cache
def template_bound():
    """Reuse the index across shards in one worker, without caching answers."""
    return packing(block(5)[1])


class PackingExtension(unittest.TestCase):
    def test_extension(self):
        demands = block(5)[1]
        rows = sorted(rows_of_four(demands))
        self.assertEqual(len(rows), 12904)
        rows += independent_rows(demands)
        self.assertEqual(self.check_rows(representatives(rows), target), 1)

    def check_rows(self, rows, target):
        bound = template_bound()
        outside = [i for i, g in enumerate(SQUARES) if 5 in g]
        self.assertEqual(len(outside), 24)
        special = 0
        for row in rows:
            a = row.bit_count()
            top = min(24, 5 * a // 2)
            omitted = lift(row, 4)
            score = bound(omitted)
            if score >= target(top):
                continue
            if row == 105:
                special += 1
                self.assertEqual(omitted, {0, 3, 5, 6})
                # Supports 145 and 245. Permute 123 to choose these two.
                first = [i for i, g in enumerate(SQUARES)
                         if tuple(map(abs, g)) == (1, 4, 5)]
                second = [i for i, g in enumerate(SQUARES)
                          if tuple(map(abs, g)) == (2, 4, 5)]
                self.assertEqual(len(first) * len(second), 64)
                for i in first:
                    for j in second:
                        self.assertGreaterEqual(bound(omitted | {i, j}), target(top))
                continue

            one = {i: bound(omitted | {i}) for i in outside}

            @cache
            def two(i, j):
                return bound(omitted | {i, j})

            for m in range(max(9, a), top + 1):
                if score >= target(m):
                    continue
                self.assertGreater(m, a)
                weak = {i for i in outside if one[i] < target(m)}
                candidates = weak | {flip(i) for i in weak}
                if len(candidates) < m - a:
                    continue
                # Flip bit five to put one of the extra omissions in weak.
                for i in weak:
                    possible = sum(
                        two(i, j) < target(m) for j in candidates if j != i
                    )
                    self.assertLess(possible, m - a - 1, (row, m, i))
        return special
