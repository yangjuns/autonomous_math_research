"""Small exhaustive check of the four-path lemma in docs/DEPTH_FOUR.md."""

import unittest
from collections import Counter
from itertools import combinations, product

from lab import sat


def prefixes(labels=()):
    """List the seven internal nodes in breadth-first order."""
    if len(labels) == 7:
        yield labels
        return
    i = len(labels)
    ancestors = set()
    while i:
        i = (i - 1) // 2
        ancestors.add(labels[i])
    for label in range(1, max(labels, default=0) + 2):
        if label not in ancestors:
            yield from prefixes(labels + (label,))


def has_four_paths(labels):
    # Row (a,b) specifies the root and second answers. Try every choice
    # of the third answer in each row, then every signed pair directly.
    rows = list(product(range(2), repeat=2))
    pairs = [
        {s * u, t * v}
        for u, v in combinations(sorted(set(labels)), 2)
        for s, t in product((-1, 1), repeat=2)
    ]
    for third in product((-1, 1), repeat=4):
        paths = [
            {
                (2 * a - 1) * labels[0],
                (2 * b - 1) * labels[1 + a],
                c * labels[3 + 2 * a + b],
            }
            for (a, b), c in zip(rows, third)
        ]
        if all(any(pair.isdisjoint(path) for path in paths) for pair in pairs):
            return True
    return False


class DepthFour(unittest.TestCase):
    def test_all_prefixes(self):
        counts = Counter()
        for labels in prefixes():
            self.assertTrue(has_four_paths(labels), labels)
            counts[max(labels)] += 1
        self.assertEqual(counts, {3: 2, 4: 22, 5: 31, 6: 11, 7: 1})

    def test_sharp_examples(self):
        for k in (2, 3):
            groups = [(1, 2), (1, -2), (-1, 3), (-1, -3)] * k
            formula = [
                [x, y, 3 * i + 4, 3 * i + 5, 3 * i + 6]
                for i, (x, y) in enumerate(groups)
            ]
            self.assertEqual(sat.adaptive(formula)[0], k + 2)
            self.assertEqual(len(sat.coverage(formula)), 4 * k + 3)
