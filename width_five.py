"""Construct the width-five witnesses in docs/WIDTH_FIVE.md, entirely offline."""

import argparse
import json
from functools import cache
from itertools import combinations, product
from pathlib import Path

from lab import sat


def faces(m, width):
    """Signed guards, falsifying assignments as a bit mask. Bit i sets core i+1."""
    for coords in combinations(range(1, m + 1), width):
        for signs in product((1, -1), repeat=width):
            guard = tuple(x * s for x, s in zip(coords, signs))
            yield (
                guard,
                sum(
                    1 << a
                    for a in range(1 << m)
                    if all(bool(a & (1 << (abs(x) - 1))) == (x < 0) for x in guard)
                ),
            )


@cache
def block(m):
    """Return the local unsigned demands with one signed guard per demand.

    An event vertex is queried exactly on the core assignments in its mask.
    Size-two demands are padded with a fresh variable when forming a CNF.
    """
    if m not in (4, 5):
        raise ValueError("expected four or five core bits")
    squares = [(g, e) for g, e in faces(m, 3) if m == 5 or 4 in map(abs, g)]
    events = [e for _, e in squares]
    if m == 5:
        events.extend(
            e ^ (1 << i) for _, e in squares for i in range(32) if e & (1 << i)
        )
    demands = []
    covering = {}
    for guard, face in faces(m, 2):
        if m == 5 and demands:
            # Map the first two fixed zero coordinates to the new guard,
            # filling remaining coordinates in increasing order.
            coordinates = [abs(g) - 1 for g in guard]
            coordinates += [j for j in range(m) if j not in coordinates]
            flip = sum(1 << (-g - 1) for g in guard if g < 0)
            points = [1 << (flip ^ sum(1 << j for i, j in enumerate(coordinates)
                                      if x & (1 << i))) for x in range(32)]
            rename = [event_id[sum(points[i] for i in indices)] for indices in support]
            # Reproduce the original loop order. Sorted pairs come first.
            # For triples the outer index is the least event covering
            # the first point, then the other two indices in ascending order.
            here = [e & (face & -face) for e in events]
            ordered = []
            for i, j, k in triples:
                a, b, c = sorted((rename[i], rename[j], rename[k]))
                key = (a, b, c) if here[a] else (b, a, c) if here[b] else (c, a, b)
                ordered.append((key, (a, b, c)))
            demands.extend((guard, pair) for pair in sorted(
                tuple(sorted((rename[i], rename[j]))) for i, j in pairs))
            demands.extend((guard, edge) for _, edge in sorted(ordered))
            continue
        # Only events contributing to this face can be part of a minimal cover.
        active = [i for i, e in enumerate(events) if e & face]
        for i, j in combinations(active, 2):
            if not face & ~(events[i] | events[j]):
                demands.append((guard, (i, j)))
        # At least one event must contain the first point. Use this to avoid
        # a cubic search over all events, retaining each triple exactly once.
        point = face & -face
        for i in active:
            if not events[i] & point:
                continue
            others = [j for j in active if j > i or not events[j] & point]
            for j in others:
                gap = face & ~(events[i] | events[j])
                if not gap:
                    continue
                if gap not in covering:
                    covering[gap] = [k for k, e in enumerate(events) if not gap & ~e]
                for k in covering[gap]:
                    if j >= k or (k <= i and events[k] & point):
                        continue
                    if not face & ~(events[i] | events[k]):
                        continue
                    if not face & ~(events[j] | events[k]):
                        continue
                    demands.append((guard, tuple(sorted((i, j, k)))))
        if m == 5:
            event_id = {e: i for i, e in enumerate(events)}
            support = [[x for x in range(32) if e >> x & 1] for e in events]
            pairs = [edge for _, edge in demands if len(edge) == 2]
            triples = [edge for _, edge in demands if len(edge) == 3]
    return tuple(events), tuple(demands)


def witness(k=5):
    """Explicit CNF, fixed set and adaptive policy for the four-core family."""
    if type(k) is not int or k < 1:
        raise ValueError("positive block count required")
    events, demands = block(4)
    clauses = [(i, 2 * i + 3, 2 * i + 4) for i in range(1, 5)]
    fixed = [1, 2, 3, 4]
    tails = [[] for _ in range(16)]
    fresh = 13
    for _ in range(k):
        start = fresh
        fresh += len(events)
        for i, event in enumerate(events):
            for a, tail in enumerate(tails):
                if event & (1 << a):
                    tail.append(start + i)
            if min(a.bit_count() for a in range(16) if event & (1 << a)) != 1:
                fixed.append(start + i)
        for guard, edge in demands:
            clause = guard + tuple(start + i for i in edge)
            if len(edge) == 2:
                clause += (fresh,)
                fresh += 1
            clauses.append(clause)
    return {
        "clauses": sat.canonical(clauses),
        "fixed": fixed,
        "core": [1, 2, 3, 4],
        "tails": tails,
    }


def large_template():
    """One compressed block. Each layer has 80 private squares.

    The 320 three-point events are shared by the five layers. Each two-event
    cover gets a separate fresh padding variable upon expansion.
    """
    events, demands = block(5)
    return {
        "core": [1, 2, 3, 4, 5],
        "layers": 5,
        "private_masks": events[:80],
        "shared_masks": events[80:],
        "demands": demands,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blocks", type=int, default=5)
    parser.add_argument("--output", type=Path, help="write explicit four-core witness")
    parser.add_argument("--large", action="store_true", help="count five-core template")
    parser.add_argument(
        "--template", type=Path, help="write compressed five-core block"
    )
    args = parser.parse_args()
    data = witness(args.blocks)
    print(
        "Four-core witness",
        len(sat.variables(data["clauses"])),
        "variables,",
        len(data["clauses"]),
        "clauses,",
        len(data["fixed"]),
        "fixed,",
        4 + max(map(len, data["tails"])),
        "adaptive",
    )
    if args.output:
        args.output.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    if args.template:
        args.template.write_text(
            json.dumps(large_template(), separators=(",", ":")) + "\n"
        )
    if args.large:
        events, demands = block(5)
        print("Five-core template", len(events), "events,", len(demands), "demands")


if __name__ == "__main__":
    main()
