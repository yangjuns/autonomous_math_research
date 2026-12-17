"""Offline checks for the proofs and compressed witnesses in docs/WIDTH_FIVE.md."""

import unittest
from collections import Counter
from fractions import Fraction as F
from itertools import combinations, product
from math import comb

from lab import sat
from width_five import block, large_template, witness


def subcubes(m, width):
    """Sets of points, independently of the generator's mask representation."""
    for coords in combinations(range(m), width):
        for values in product((0, 1), repeat=width):
            yield {
                a for a in range(2**m) if tuple((a >> i) & 1 for i in coords) == values
            }


def profiles():
    """Enumerate independent sets on all 32 three-coordinate labels in Q4."""
    labels = list(subcubes(4, 3))
    guards = list(subcubes(4, 2))
    forbidden = [[] for _ in labels]
    gaps = [[] for _ in labels]
    for i, j in combinations(range(32), 2):
        for g in guards:
            rest = g - labels[i] - labels[j]
            if not rest:
                forbidden[j].append(1 << i)
            elif len(rest) == 1:
                gaps[j].append((1 << i, 1 << next(iter(rest))))
        for k in range(j + 1, 32):
            union = labels[i] | labels[j] | labels[k]
            if any(g <= union for g in guards):
                forbidden[k].append((1 << i) | (1 << j))

    def visit(start, chosen, missing):
        yield chosen, missing
        for i in range(start, 32):
            if any(chosen & f == f for f in forbidden[i]):
                continue
            extra = missing
            for bit, gap in gaps[i]:
                if chosen & bit:
                    extra |= gap
            yield from visit(i + 1, chosen | (1 << i), extra)

    masks = [sum(1 << a for a in label) for label in labels]
    counts = Counter()
    least = {}
    by_support = {}
    maximal = set()
    for chosen, gaps_mask in visit(0, 0, 0):
        n = chosen.bit_count()
        counts[n] += 1
        incident = sum(bool(mask & gaps_mask) for mask in masks)
        least[n] = min(least.get(n, 32), incident)
        # Consecutive groups of eight labels have the same support.
        signature = tuple(
            sorted(((chosen >> i) & 255).bit_count() for i in range(0, 32, 8))
        )
        by_support[signature] = min(by_support.get(signature, 32), incident)
        if n == 12:
            maximal.add(chosen)
    centers = {
        sum(
            1 << i
            for i, s in enumerate(labels)
            if min((a ^ z).bit_count() for a in s) == 1
        )
        for z in range(16)
    }
    return counts, least, maximal, centers, by_support


def occupancy_bounds(by_support):
    """Each pair of four-coordinate sets shares one three-bit support.

    Order the five sets by nondecreasing total omissions. At row i enumerate
    the still unknown entries above the diagonal of the symmetric matrix.
    """

    def visit(i, rows, sizes, incidence):
        if i == 5:
            if sizes.count(12) < 3:
                e = 30 - sum(sizes) // 2
                yield 10 * e + max(240, 3 * incidence)
            return
        known = tuple(rows[j][i - j - 1] for j in range(i))
        for new in product(range(5), repeat=4 - i):
            signature = tuple(sorted(known + new))
            s = sum(signature)
            if (sizes and s < sizes[-1]) or signature not in by_support:
                continue
            yield from visit(
                i + 1, rows + (new,), sizes + (s,), incidence + by_support[signature]
            )

    return visit(0, (), (), 0)


def can_hit(edges, budget):
    if not edges:
        return True
    if budget == 0:
        return False
    return any(can_hit([t for t in edges if v not in t], budget - 1) for v in edges[0])


class WidthFive(unittest.TestCase):
    def test_explicit_cnf(self):
        w = witness()
        f = w["clauses"]
        self.assertEqual((len(sat.variables(f)), len(f)), (312, 1144))
        fixed = set(w["fixed"])
        self.assertEqual(len(fixed), 79)
        self.assertTrue(all(len(set(map(abs, c)) - fixed) <= 2 for c in f))
        self.assertEqual([len(c) for c in f].count(3), 4)
        self.assertTrue(all(len(c) in (3, 5) for c in f))
        self.assertEqual(len(w["tails"]), 16)
        for a, tail in enumerate(w["tails"]):
            rest = f
            for x in w["core"]:
                rest = sat.restrict(rest, x if a & (1 << (x - 1)) else -x)
            triples = [set(c) for c in rest if len(c) > 2]
            self.assertEqual(len(set(tail)), 15)
            self.assertTrue(all(len(t) == 3 and t.intersection(tail) for t in triples))
            # On each input, 15 disjoint active private triples and four
            # disjoint forcing clauses each need at least one query.
            used = set(range(1, 13))
            for t in sorted(triples, key=max):
                if used.isdisjoint(t):
                    used.update(t)
            self.assertEqual(len(used), 12 + 3 * 15)

    def test_fixed_lower_from_actual_clauses(self):
        # Fix the cores. Project away padding only after checking uniqueness.
        f = witness(1)["clauses"]
        private = [tuple(x - 13 for x in c if x > 12) for c in f if len(c) == 5]
        self.assertEqual(
            Counter(i for t in private for i in t if i >= 24), Counter(range(24, 60))
        )
        edges = [sum(1 << i for i in t if i < 24) for t in private]
        pairs = [e for e in edges if e.bit_count() == 2]
        self.assertEqual(len(pairs), 36)
        options = [
            [s << i for s in range(256) if not any((s << i) & e == e for e in pairs)]
            for i in (0, 8, 16)
        ]
        self.assertEqual(list(map(len, options)), [35] * 3)
        best = 0
        for parts in product(*options):
            mask = sum(parts)
            if mask.bit_count() > best and all(e & mask != e for e in edges):
                best = mask.bit_count()
        self.assertEqual(best, 9)

    def test_four_coordinate_table(self):
        counts, least, maximal, centers, by_support = profiles()
        self.assertEqual(
            counts,
            dict(
                enumerate(
                    [
                        1,
                        32,
                        448,
                        3232,
                        12904,
                        29440,
                        39648,
                        32768,
                        17000,
                        5632,
                        1248,
                        192,
                        16,
                    ]
                )
            ),
        )
        self.assertEqual(
            least, dict(enumerate([0, 0, 0, 0, 0, 8, 8, 15, 16, 19, 20, 20, 20]))
        )
        self.assertEqual(maximal, centers)
        self.assertEqual(len(by_support), 49)
        bounds = list(occupancy_bounds(by_support))
        self.assertEqual((len(bounds), min(bounds)), (64689, 320))

    def test_shared_events_per_guard(self):
        # The 24 three-point subsets of square faces in a 3-cube.
        corners = [face - {a} for face in subcubes(3, 1) for a in face]
        self.assertEqual(len(set(map(frozenset, corners))), 24)
        edges = [
            (i, j, k)
            for i, j, k in combinations(range(24), 3)
            if len(corners[i] | corners[j] | corners[k]) == 8
        ]
        self.assertEqual(len(edges), 96)
        self.assertFalse(can_hit(edges, 8))
        self.assertTrue(can_hit(edges, 9))

    def test_five_core_template(self):
        template = large_template()
        events, demands = block(5)
        self.assertEqual((len(events), len(demands)), (400, 82200))
        self.assertEqual(len(set(events)), 400)
        self.assertEqual(
            set(events[:80]), {sum(1 << a for a in s) for s in subcubes(5, 3)}
        )
        self.assertEqual(
            set(events[80:]),
            {e ^ (1 << a) for e in events[:80] for a in range(32) if e & (1 << a)},
        )
        for a in range(32):
            load = template["layers"] * sum(bool(e & (1 << a)) for e in events[:80])
            load += sum(bool(e & (1 << a)) for e in events[80:])
            self.assertEqual(load, 80)
        guards = {}
        for guard, edge in demands:
            if guard not in guards:
                self.assertEqual(len(set(map(abs, guard))), 2)
                guards[guard] = sum(
                    1 << a
                    for a in range(32)
                    if all(((a >> (abs(x) - 1)) & 1) == int(x < 0) for x in guard)
                )
            union = 0
            for i in edge:
                union |= events[i]
            self.assertEqual(guards[guard] & ~union, 0)
        # Verify the generator includes all required projected constraints.
        # An 8-point face covered by <=3 events must use a first event
        # containing >=3 points there, and a second covering >=2 more.
        covering_points = {}
        for i, e in enumerate(events):
            s = e
            while s:
                covering_points.setdefault(s, []).append(i)
                s = (s - 1) & e
        expected = set()
        for guard, g in guards.items():
            for i, e in enumerate(events):
                if (e & g).bit_count() < 3:
                    continue
                for j, h in enumerate(events):
                    if (g & ~e & h).bit_count() < 2:
                        continue
                    gap = g & ~(e | h)
                    if not gap:
                        expected.add((guard, tuple(sorted((i, j)))))
                    else:
                        for k in covering_points.get(gap, ()):
                            if g & ~(e | events[k]) and g & ~(h | events[k]):
                                expected.add((guard, tuple(sorted((i, j, k)))))
        self.assertEqual(len(guards), 40)
        self.assertTrue(set(demands) == expected)

    def test_center_case(self):
        events, demands = block(5)
        omitted = {
            i
            for i, e in enumerate(events[:80])
            if min(a.bit_count() for a in range(32) if e & (1 << a)) == 1
        }
        self.assertEqual(len(omitted), 30)
        # Any three full four-coordinate projections fix a common
        # center on nine supports. Ignore the remaining support entirely.
        for missing in range(10):
            known = {i for i in omitted if i // 8 != missing}
            self.assertEqual(len(known), 27)
            forced = set()
            pairs = set()
            for _, edge in demands:
                rest = set(edge) - known
                if not rest:
                    self.fail("omitted labels cover a guard")
                if min(rest) < 80:
                    continue
                if len(rest) == 1:
                    forced.update(rest)
                if len(rest) == 2:
                    pairs.add(tuple(sorted(rest)))
            self.assertEqual(len(forced), 150)
            used = forced.copy()
            for i, j in sorted(pairs):
                if i not in used and j not in used:
                    used.update((i, j))
            self.assertGreaterEqual(len(used), 170)

    def test_upper_bound_arithmetic(self):
        t = F(2, 21)
        a = F(1, 4) - 2 * t
        low = a
        for high, d, k, n in [
            (F("0.0773"), 12, 8, 3),
            (F("0.0836"), 19, 12, 4),
            (F("0.0876"), 25, 16, 4),
            (F("0.093"), 41, 25, 5),
            (t, 55, 32, 6),
        ]:
            self.assertLess(low, high)
            tail = F(sum((i - k) * comb(d, i) for i in range(k + 1, d + 1)), 2**d)
            self.assertLess(k * high + tail, d * a)
            cost = (1 - (1 - 4 * low) ** n) / low + F(4 * comb(d - 1, 2), 6**n)
            self.assertLess(cost, F(21, 2))
            low = high
        self.assertEqual(low, t)
