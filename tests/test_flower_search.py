"""Cross-check fixed-set branching without trusting its reduction or search."""

import unittest
from collections import Counter
from itertools import combinations, product

from lab import sat
from tools.flower_search import minimum, petals, triples
from width_five import witness


class FlowerSearch(unittest.TestCase):
    def check_small(self, formula):
        # The reference checks every assignment of each proposed fixed set.
        best = sat.fixed(formula)
        for incumbent in (best, sat.variables(formula)):
            answer, _ = minimum(formula, incumbent)
            self.assertEqual(len(answer), len(best))
            self.assertEqual(len(set(answer)), len(answer))
            for signs in product((-1, 1), repeat=len(answer)):
                residual = sat.canonical(formula)
                for v, sign in zip(answer, signs, strict=True):
                    residual = sat.restrict(residual, sign * v)
                self.assertTrue(sat.qualifies(residual))

    def test_every_five_vertex_triple_family(self):
        universe = list(combinations((-11, 3, -5, 19, 8), 3))
        for mask in range(1 << len(universe)):
            self.check_small([e for i, e in enumerate(universe) if mask >> i & 1])

    def test_mixed_widths_and_bad_incumbent(self):
        formula = [(), (-11,), (8, -3), (1, 2, -3, 4), (1, -2, 3, -4, 5), (5, -4, 3)]
        self.check_small(formula + [tuple(reversed(formula[-2]))])
        with self.assertRaises(ValueError):
            minimum(formula, [1, 1, 2])
        with self.assertRaises(ValueError):
            minimum([(1, -1, 3)], [1])

    def test_disjoint_petals_and_strict_threshold(self):
        edges = {(1, 2, 3), (1, 4, 5), (1, 6, 7)}
        self.assertEqual(set(petals(edges, 2)), {1})
        self.assertEqual(petals(edges, 3), {})
        self.assertEqual(petals({(1, 2, 3), (1, 2, 4), (1, 2, 5)}, 2), {})
        self.check_small(sorted(edges))

    def test_witness_and_reuse(self):
        w = witness(5)
        formula = w["clauses"]
        answer, stats = minimum(formula, w["fixed"])
        self.assertEqual(len(set(answer)), 79)
        self.assertTrue(all(len(set(map(abs, c)) - set(answer)) <= 2 for c in formula))
        self.assertEqual(stats["triples"], 5164)
        self.assertEqual(stats["remaining"], 1140)
        self.assertEqual((stats["components"], stats["solved"]), (5, 1))
        self.assertEqual(stats["petals"], {1: 92, 2: 92, 3: 92, 4: 104})

        independent = {
            frozenset(map(abs, t)) for c in formula for t in combinations(c, 3)
        }
        edges = triples(formula)
        self.assertEqual({frozenset(t) for t in edges}, independent)
        self.assertEqual(petals(edges, 79, by_degree=False), {})
        flowers = petals(edges, 79)
        self.assertEqual(set(flowers), {1, 2, 3, 4})
        for core, pairs in flowers.items():
            self.assertGreater(len(pairs), 79)
            self.assertEqual(len({v for pair in pairs for v in pair}), 2 * len(pairs))
            for pair in pairs:
                self.assertIn(frozenset((core, *pair)), independent)

        # No implementation component IDs or cache keys used here.
        residual = {t for t in independent if t.isdisjoint(flowers)}
        pattern = {t for t in residual if max(t) < 73}
        self.assertEqual(len(pattern), 228)
        self.assertEqual(
            residual,
            {frozenset(x + 60 * k for x in t) for t in pattern for k in range(5)},
        )
        # Remove degree-one padding. A selected padding variable can be
        # replaced by another member of its sole triple for no extra cost.
        degrees = Counter(x for t in pattern for x in t)
        self.assertEqual({v for v in degrees if degrees[v] > 1}, set(range(13, 37)))
        demands = {sum(1 << (x - 13) for x in t if x < 37) for t in pattern}
        self.assertEqual(Counter(t.bit_count() for t in demands), {2: 36, 3: 192})
        # Enumerate omissions in three groups of eight, retaining all
        # possibilities that avoid a two-element demand within a group.
        options = []
        for offset in (0, 8, 16):
            options.append(
                [
                    m << offset
                    for m in range(256)
                    if all(
                        (m << offset) & d != d for d in demands if d.bit_count() == 2
                    )
                ]
            )
        self.assertEqual(list(map(len, options)), [35, 35, 35])
        most_omitted = max(
            m.bit_count()
            for a, b, c in product(*options)
            for m in (a | b | c,)
            if all(m & d != d for d in demands)
        )
        self.assertEqual(most_omitted, 9)
        self.assertEqual(4 + 5 * (24 - most_omitted), len(answer))
