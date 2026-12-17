"""Offline certificate for the two-layer construction in docs/WIDTH_PACKING.md."""

import unittest
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import combinations

from tests.test_width_lower import LABELS, SQUARES, lift, representatives
from width_five import block


def independent_rows(demands, minimum=5, *, orbit_prefix=False):
    """Exclude a demand's largest index once all smaller ones are selected."""
    # A signed permutation fixing the missing coordinate of the last
    # support acts on its eight signs as on the first support with bit
    # four fixed. The least row in an orbit must minimize its top byte.
    # Visit this byte first so nonminimal prefixes can be pruned.
    labels = LABELS[24:] + LABELS[:24] if orbit_prefix else LABELS
    local = {SQUARES.index(g): i for i, g in enumerate(labels)}
    blocked = [0] * len(LABELS)
    pairs = [defaultdict(int) for _ in LABELS]
    for _, edge in demands:
        if all(x in local for x in edge):
            bits = sorted(local[x] for x in edge)
            if len(bits) == 2:
                i, j = bits
                blocked[i] |= 1 << j
            else:
                i, j, k = bits
                pairs[j][1 << i] |= 1 << k

    if orbit_prefix:
        minimal = set(representatives(range(256), fixed=True))

    def visit(choices, chosen):
        extend_prefix = orbit_prefix and chosen < 256 and chosen not in minimal
        if not extend_prefix and chosen.bit_count() >= minimum:
            yield ((chosen & 255) << 24 | chosen >> 8) if orbit_prefix else chosen
        while choices:
            bit = choices & -choices
            # Do allow extensions of a nonminimal byte into a minimal one.
            if extend_prefix and bit >= 256:
                break
            choices ^= bit
            i = bit.bit_length() - 1
            remaining = choices & ~blocked[i]
            for first, excluded in pairs[i].items():
                if chosen & first:
                    remaining &= ~excluded
            yield from visit(remaining, chosen | bit)

    return sorted(visit((1 << len(LABELS)) - 1, 0))


def packing(demands):
    """Index the demands by square variables, packing disjoint remainders."""
    conflicts = defaultdict(int)
    singles = defaultdict(int)
    pairs = [defaultdict(int) for _ in range(80)]
    triples = []
    incident = [0] * 400
    # block(5) sorts each demand. Pairs contain two squares, and each
    # triple has its square indices before its shared indices.
    for _, edge in demands:
        if edge[-1] < 80:
            # For a pair the second square already witnesses a conflict.
            conflicts[edge[:2]] |= 1 << edge[-1]
        elif edge[1] < 80:
            singles[edge[:2]] |= 1 << edge[2]
        elif edge[0] < 80:
            i, x, y = edge
            pairs[i][x] |= 1 << y
            pairs[i][y] |= 1 << x
        else:
            for v in edge:
                incident[v] |= 1 << len(triples)
            triples.append(edge)

    neighbors = [list(row.items()) for row in pairs]
    all_triples = (1 << len(triples)) - 1
    bits = [1 << i for i in range(400)]
    in_projection = [5 not in map(abs, g) for g in SQUARES]

    @lru_cache(maxsize=1)
    def projection_graph(base):
        # Successive extensions of the same four-coordinate projection
        # share most edges. Only the adjacency index is reused.
        graph = [0] * 400
        for i in base:
            for v, adjacent in neighbors[i]:
                graph[v] |= adjacent
        return graph

    # Batch removals from the much wider triple mask, four vertices at
    # a time. Entry m keeps exactly the triples avoiding that subset.
    keep = []
    for v in range(80, 400, 4):
        group = [all_triples]
        for x in range(v, v + 4):
            group += [mask & ~incident[x] for mask in group]
        keep.append(group)

    def bound(omitted):
        mask = sum(bits[i] for i in omitted)
        used = 0
        for p in combinations(sorted(omitted), 2):
            if mask & conflicts[p]:
                return 320  # Impossible joint omissions.
            used |= singles[p]
        size = used.bit_count()
        graph = projection_graph(frozenset(i for i in omitted if in_projection[i])).copy()
        for i in omitted:
            if in_projection[i]:
                continue
            for v, adjacent in neighbors[i]:
                graph[v] |= adjacent

        # One vertex bitset per binary place in the degree. This lets us
        # decrement the degrees of all neighbors together when a vertex leaves.
        degrees = [0] * (320).bit_length()
        free = ~used
        for v in range(80, 400):
            if used & bits[v]:
                continue
            degree = (graph[v] & free).bit_count()
            while degree:
                i = degree.bit_length() - 1
                degrees[i] |= bits[v]
                degree ^= bits[i]
        while degrees and not degrees[-1]:
            degrees.pop()

        def minimum(vertices):
            # Compare degree bits from high to low, breaking ties by index.
            for plane in reversed(degrees):
                vertices = (vertices & ~plane) or vertices
            return (vertices & -vertices).bit_length() - 1

        active = ~used
        while True:
            positive = 0
            for plane in degrees:
                positive |= plane
            active &= positive
            if not active:
                break
            x = minimum(active)
            y = minimum(active & graph[x])
            active ^= bits[x] | bits[y]
            used |= bits[x] | bits[y]
            size += 1
            for v in (x, y):
                # A borrow continues only where a zero bit changed to one.
                borrow = graph[v] & active
                i = 0
                while borrow:
                    degrees[i] ^= borrow
                    borrow &= degrees[i]
                    i += 1

        # Bit positions are the original order of the all-shared triples.
        available = all_triples
        used >>= 80
        for group in keep:
            available &= group[used & 15]
            used >>= 4
        while available:
            x, y, z = triples[(available & -available).bit_length() - 1]
            available &= ~(incident[x] | incident[y] | incident[z])
            size += 1
        return size

    return bound


class WidthPacking(unittest.TestCase):
    def test_extra_square(self):
        demands = block(5)[1]
        rows = independent_rows(demands)
        self.assertEqual(
            Counter(map(int.bit_count, rows)),
            {
                5: 29440, 6: 39648, 7: 32768, 8: 17000,
                9: 5632, 10: 1248, 11: 192, 12: 16,
            },
        )
        # Flipping bit five fixes the entire row and exchanges the two signs.
        outside = [i for i, g in enumerate(SQUARES) if 5 in g]
        self.assertEqual(len(outside), 24)
        bound = packing(demands)
        checked = expanded = 0
        for row in representatives(rows):
            checked += 1
            a = row.bit_count()
            omitted = lift(row, 4)
            score = bound(omitted)
            # If there are m omissions then 2m <= 5a and our target is 100+2m.
            # The two-projection check handles m >= 25.
            self.assertGreaterEqual(score, 100 + 2 * a)
            target = 100 + 2 * min(24, 5 * a // 2)
            if score < target:
                expanded += 1
                for i in outside:
                    self.assertGreaterEqual(bound(omitted | {i}), target, (row, i))
        self.assertEqual((checked, expanded), (416, 61))
