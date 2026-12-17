"""Finite four-row certificate and matching example for docs/DEPTH_SIX.md."""

import unittest
from collections import Counter
from itertools import combinations, product

from lab import sat
from tests.test_depth_four import prefixes


def next_labels(rows, maximum, chosen=()):
    """Continue the first-appearance numbering on just these four paths."""
    if len(chosen) == 4:
        yield chosen
        return
    row = rows[len(chosen)]
    for x in range(1, maximum + 2):
        if x not in row and -x not in row:
            yield from next_labels(rows, max(maximum, x), chosen + (x,))


def avoids(rows):
    # Bit i of the mask is set if row i makes this literal true.
    # A zero entry stands for a split and makes neither sign compulsory.
    masks = {}
    for i, row in enumerate(rows):
        for literal in row:
            if literal:
                masks[literal] = masks.get(literal, 0) | (1 << i)
    if 15 in masks.values():
        return False
    return all(
        a | b != 15
        for (x, a), (y, b) in combinations(masks.items(), 2)
        if abs(x) != abs(y)
    )


CHOICES = sorted(product((1, -1, 0), repeat=4), key=lambda s: s.count(0))


def can_extend(rows, labels, maximum):
    for signs in CHOICES:
        if max(maximum, *labels) + 2 * signs.count(0) > 11:
            break
        extended = [row + (s * x,) for row, s, x in zip(rows, signs, labels)]
        if avoids(extended):
            return True
    return False


def certify(prefix):
    maximum = max(prefix)
    for signs in product((1, -1), repeat=4):
        rows = [
            (
                (2 * (i // 2) - 1) * prefix[0],
                (2 * (i % 2) - 1) * prefix[1 + i // 2],
                signs[i] * prefix[3 + i],
            )
            for i in range(4)
        ]
        if not avoids(rows):
            continue
        count = 0
        for labels in next_labels(rows, maximum):
            if not can_extend(rows, labels, maximum):
                break
            count += 1
        else:
            return count
    raise AssertionError(prefix)


class DepthSix(unittest.TestCase):
    def test_all_prefixes(self):
        counts = Counter()
        for prefix in prefixes():
            counts[max(prefix), certify(prefix)] += 1
        self.assertEqual(
            counts,
            {(3, 15): 2, (4, 52): 22, (5, 151): 31, (6, 372): 11, (7, 799): 1},
        )
        self.assertEqual(sum(n * count for (_, n), count in counts.items()), 10746)

    def test_matching_example(self):
        guards = [(1, 2), (1, -2), (-1, 3), (-1, -3)] * 4
        formula = [
            [x, y, 3 * i + 4, 3 * i + 5, 3 * i + 6]
            for i, (x, y) in enumerate(guards)
        ]
        self.assertEqual(sat.adaptive(formula)[0], 6)
        self.assertEqual(len(sat.coverage(formula)), 19)
