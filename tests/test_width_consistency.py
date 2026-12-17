"""Cross-guard consistency and the 37:22 layer certificate."""

import unittest
from itertools import combinations, product

import tests.test_width_packing2 as extension
from tests.test_width_lower import representatives
from tests.test_width_packing import independent_rows
from width_five import block, faces


def tight_patterns():
    # One guard is a three-cube. Enumerate every hitting set of size <= 9.
    events = [f ^ (1 << i) for _, f in faces(3, 1) for i in range(8) if f >> i & 1]
    demands = [
        (1 << a) | (1 << b) | (1 << c)
        for a, b, c in combinations(range(24), 3)
        if events[a] | events[b] | events[c] == 255
    ]
    hits = set()

    def visit(selected, remaining):
        if not remaining:
            hits.add(selected)
        elif selected.bit_count() < 9:
            edge = remaining[0]
            while edge:
                bit = edge & -edge
                visit(selected | bit, [e for e in remaining if not e & bit])
                edge ^= bit

    visit(0, demands)
    stars = {sum(1 << j for j, e in enumerate(events) if e >> i & 1) for i in range(8)}
    if hits != stars or any(t.bit_count() != 9 for t in hits):
        raise AssertionError(("unexpected minimum hitting sets", len(hits)))
    return len(hits)


def compatible():
    events = block(5)[0][80:]
    rows = []
    for guard, cube in faces(5, 2):
        if 5 in map(abs, guard):
            continue
        local = [j for j, e in enumerate(events) if not e & ~cube]
        if len(local) != 24:
            raise AssertionError("expected 24 local events")
        mask = sum(1 << j for j in local)
        choices = []
        for x in range(32):
            if cube >> x & 1:
                star = sum(1 << j for j in local if events[j] >> x & 1)
                choices.append((star, mask ^ star))
        rows.append(choices)

    return len(rows), max_compatible(rows)


def max_compatible(rows):
    """Select at most one center per guard, maximizing the number selected."""
    # Each bit identifies one center. Joint consistency is pairwise: a conflict
    # occurs precisely when one center takes an event another one drops.
    choices = []
    masks = []
    for row in rows:
        masks.append(((1 << len(row)) - 1) << len(choices))
        choices.extend(row)
    allowed = [
        sum(1 << j for j, (take, drop) in enumerate(choices)
            if not (take & no or drop & yes))
        for yes, no in choices
    ]

    def visit(left, active, count, best):
        if count + len(left) <= best:
            return best
        if not left:
            return count
        # Branch on the guard with the fewest remaining choices first.
        guard = min(left, key=lambda mask: (active & mask).bit_count())
        rest = left - {guard}
        options = active & guard
        while options:
            bit = options & -options
            options ^= bit
            best = visit(rest, active & allowed[bit.bit_length() - 1], count + 1, best)
        # The guard may also be left unrestricted.
        return visit(rest, active, count, best)

    return visit(set(masks), (1 << len(choices)) - 1, 0, 0)


def target(m):
    return 160 - 37 * (30 - m) // 22


def projection_rows():
    demands = block(5)[1]
    rows = independent_rows(demands, minimum=4, orbit_prefix=True)
    return list(representatives(rows))


def check_shard(rows):
    return extension.PackingExtension().check_rows(rows, target)


class Consistency(unittest.TestCase):
    def test_compatible_subsets(self):
        # Compare with every direct choice (including a skipped row) on
        # small guards with overlap, forced conflicts and empty options.
        groups = ([], [(1, 0)], [(0, 1)], [(2, 1), (1, 2)], [(3, 0), (0, 3)])
        for rows in product(groups, repeat=4):
            best = 0
            for selection in product(*([None, *row] for row in rows)):
                yes = no = count = 0
                for center in selection:
                    if center is not None:
                        yes |= center[0]
                        no |= center[1]
                        count += 1
                if not yes & no:
                    best = max(best, count)
            self.assertEqual(max_compatible(rows), best, rows)

    def test_tight(self):
        self.assertEqual(tight_patterns(), 8)
        self.assertEqual(compatible(), (24, 20))
        # Each guard occurs in three of the five choices of four coordinates.
        self.assertGreaterEqual(5 * 4, 3 * 6 + 1)
        self.assertEqual((9 * 40 + 7 + 2) // 3, 123)

    def test_extension(self):
        rows = projection_rows()
        self.assertEqual(len(rows), 469)
        self.assertEqual(check_shard(rows), 1)
        for m in range(31):
            if m <= 8:
                self.assertLessEqual(target(m), 123)
            if m >= 25:
                self.assertLessEqual(target(m), 159 if m < 30 else 160)
            self.assertGreaterEqual(37 * (80 - m) + 22 * target(m), 5370)
        self.assertGreater(537 * 53, 276 * 103)
