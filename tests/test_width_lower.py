"""Check the 98/19 construction in docs/WIDTH_LOWER.md with integer arithmetic."""

import unittest
from collections import Counter, defaultdict
from itertools import combinations, permutations

from width_five import block, faces


LABELS = [g for g, _ in faces(4, 3)]
SQUARES = [g for g, _ in faces(5, 3)]


def projections():
    """Enumerate independent subsets of the four-cube edges of size >= 8."""
    masks = [e for _, e in faces(4, 3)]
    guards = [g for _, g in faces(4, 2)]
    bad = [[] for _ in masks]
    for i, j in combinations(range(32), 2):
        pair = masks[i] | masks[j]
        if any(not g & ~pair for g in guards):
            bad[j].append(1 << i)
        for k in range(j + 1, 32):
            if any(not g & ~(pair | masks[k]) for g in guards):
                bad[k].append((1 << i) | (1 << j))

    def visit(start, chosen):
        if chosen.bit_count() >= 8:
            yield chosen
        for i in range(start, 32):
            if all(chosen & f != f for f in bad[i]):
                yield from visit(i + 1, chosen | (1 << i))

    return sorted(visit(0, 0))


def representatives(rows, fixed=False):
    """For a pair keep coordinate four separate from the shared support."""
    transforms = []
    for perm in permutations(range(1, 5)):
        if fixed and perm[3] != 4:
            continue
        for flip in range(16):
            def change(i):
                sign = -1 if flip & (1 << (abs(i) - 1)) else 1
                return sign * (1 if i > 0 else -1) * perm[abs(i) - 1]

            transforms.append(
                [
                    1 << LABELS.index(tuple(sorted(map(change, g), key=abs)))
                    for g in LABELS
                ]
            )
    seen = set()
    for row in rows:
        if row not in seen:
            yield row
            indices = [i for i in range(32) if row & (1 << i)]
            seen.update(sum(t[i] for i in indices) for t in transforms)


def lift(row, last):
    return {
        SQUARES.index(tuple(last * (x // 4) if abs(x) == 4 else x for x in g))
        for i, g in enumerate(LABELS)
        if row & (1 << i)
    }


def packing():
    """Index one-square and two-square constraints for repeated queries."""
    conflicts = defaultdict(list)
    singles = defaultdict(set)
    pairs = defaultdict(set)
    for _, d in block(5)[1]:
        if d[-1] < 80:
            conflicts[d[0]].append(set(d))
        elif d[1] < 80:
            singles[d[:2]].add(d[2])
        elif d[0] < 80:
            pairs[d[0]].add(d[1:])

    def bound(omitted):
        if any(c <= omitted for i in omitted for c in conflicts[i]):
            return 320  # Impossible joint omissions.
        forced = set().union(*(singles[p] for p in combinations(sorted(omitted), 2)))
        graph = defaultdict(set)
        for i in omitted:
            for x, y in pairs[i]:
                if x not in forced and y not in forced:
                    graph[x].add(y)
                    graph[y].add(x)
        matched = 0

        def key(v):
            return len(graph[v]), v

        while graph:
            x = min(graph, key=key)
            y = min(graph[x], key=key)
            for v in (x, y):
                for u in graph.pop(v, ()):
                    graph[u].remove(v)
                    if not graph[u]:
                        del graph[u]
            matched += 1
        return len(forced) + matched

    return bound


class WidthLower(unittest.TestCase):
    def test_projection_packing(self):
        self.assertEqual(block(5)[0][:80], tuple(e for _, e in faces(5, 3)))
        self.assertEqual(LABELS[:8], [g for g, _ in faces(3, 3)])
        rows = projections()
        self.assertEqual(
            Counter(map(int.bit_count, rows)),
            {8: 17000, 9: 5632, 10: 1248, 11: 192, 12: 16},
        )
        bound = packing()
        one = {n: 320 for n in range(8, 13)}
        for row in representatives(rows):
            n = row.bit_count()
            one[n] = min(one[n], bound(lift(row, 4)))
        self.assertEqual(one, {8: 132, 9: 135, 10: 137, 11: 138, 12: 138})

        large = [r for r in rows if r.bit_count() >= 10]
        right = defaultdict(list)
        for r in rows:
            if r.bit_count() < 9:
                continue
            right[r & 255].append((r.bit_count(), lift(r, 5)))
        two = {}
        for r in representatives(large, fixed=True):
            left = lift(r, 4)
            for n, other in right[r & 255]:
                if n <= r.bit_count() and (n >= 10 or r.bit_count() == 12):
                    key = r.bit_count(), n
                    two[key] = min(two.get(key, 320), bound(left | other))
        self.assertEqual(len(two), 7)
        self.assertGreaterEqual(min(two.values()), 140)
        self.assertGreaterEqual(min(v for (a, b), v in two.items() if b >= 10), 159)
        self.assertEqual(two[12, 12], 160)

        for e in range(31):
            for a in range(13):
                for b in range(a + 1):
                    if a + b <= 60 - 2 * e <= a + 4 * b:
                        cost = max(120, one.get(a, 0), two.get((a, b), 0))
                        self.assertGreaterEqual(10 * e + 3 * cost, 480)
