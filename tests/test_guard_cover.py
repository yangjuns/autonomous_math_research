import unittest
from collections import Counter
from itertools import combinations, product

import width_five
from lab import sat
from tools.guard_cover import certificate, covers


class GuardCover(unittest.TestCase):
    def test_all_signs(self):
        for colors, count in [(1, 2), (2, 4), (3, 4), (4, 5), (5, 6), (10, 6)]:
            guards = width_five.faces(colors, min(colors, 2))
            f = [g + (11, 12, -13) for g, _ in guards]
            rows = certificate(f)
            self.assertEqual(len(rows), count)
            self.assertTrue(covers(f, rows))
        self.assertFalse(covers(f, rows[:1]))

    def test_five_rows(self):
        faces = list(width_five.faces(5, 2))
        masks = [
            sum(1 << j for j, (_, face) in enumerate(faces) if face >> i & 1)
            for i in range(32)
        ]
        counts = Counter(
            (a | b | c | d | e).bit_count() for a, b, c, d, e in combinations(masks, 5)
        )
        self.assertEqual(
            (sum(counts.values()), max(counts), counts[38]), (201376, 38, 2240)
        )

    def test_templates(self):
        f = width_five.witness(1)["clauses"]
        self.assertEqual(len(certificate(f)), 5)
        self.assertTrue(covers(f, certificate(f)))
        for m in (4, 5):
            self.assertEqual(
                {g for g, _ in width_five.block(m)[1]},
                {g for g, _ in width_five.faces(m, 2)},
            )

    def test_singletons_and_reuse(self):
        f = [(1, 2, 3, 4, 5), (-1, 2, 3, 4, 6), (7, -2, 8)]
        self.assertEqual(len(certificate(f)), 2)
        self.assertTrue(covers(f, certificate(f)))
        self.assertEqual(len(certificate(f[:1])), 1)
        with self.assertRaises(ValueError):
            certificate([(1, 2, 3, 4, 5), (-1, -2, 3, 4, 5)], {1: 0, 2: 0})
        with self.assertRaises(ValueError):
            certificate([(1, 2, 3, 4, 5, 6)])

    def test_small_cubes(self):
        # Check both the pointwise active-triple bound and the certificate
        # width by directly restricting every subset on every input.
        f = sat.canonical(
            [
                (-4, -7, -2, -1),
                (6, 2, -3, 5),
                (7, 5, 6, -3),
                (-4, -7, -6, -2),
                (-5, 1, -7),
                (-1, 6, 5, 4),
                (-2, -5, -7),
                (4, 7, -6, -5),
            ]
        )
        xs = sat.variables(f)
        counts = Counter()
        for x in product(*[(-i, i) for i in xs]):
            active = [
                t
                for c in f
                for t in combinations(c, 3)
                if set(x).isdisjoint(set(c) - set(t))
            ]
            r = len(sat.coverage(active))

            def qualifies(subset, f=f):
                for lit in subset:
                    f = sat.restrict(f, lit)
                return sat.qualifies(f)

            cost = next(k for k in range(8) if any(map(qualifies, combinations(x, k))))
            self.assertLessEqual(r, cost)
            counts[cost] += 1
        self.assertEqual(counts, {2: 64, 3: 64})
        self.assertEqual(sat.adaptive(f)[0], 4)
        self.assertEqual(len(sat.fixed(f)), 4)

    def test_signed_pair_projection(self):
        from tools.guard_cover import five_color_certificate

        pairs = [g for g, _ in width_five.faces(5, 2)]
        colors = {x: x for x in range(1, 6)}
        count = 0
        for a, b in combinations(pairs, 2):
            if len(set(a) & set(b)) != 1 or len(set(map(abs, a + b))) != 3:
                continue
            f = [g + (6, -7, 8) for g in pairs if g not in (a, b)]
            cert = five_color_certificate(f, colors)
            self.assertTrue(covers(f, cert))
            count += 1
        self.assertEqual(count, 240)
        full = [g + (6, -7, 8) for g in pairs]
        self.assertIsNone(five_color_certificate(full, colors))
        # Two missing complete pairs (all signs) use four coordinates.
        # Extra clauses give a complete five-color vocabulary even if edges vanish.
        limited = [
            g + (6, -7, 8) for g in pairs if set(map(abs, g)) not in ({1, 2}, {3, 4})
        ]
        self.assertEqual(len(limited), 32)
        self.assertIsNone(five_color_certificate(limited, colors))
        self.assertTrue(
            covers(limited[:-1], five_color_certificate(limited[:-1], colors))
        )
