"""Exact three-input circuit synthesis, free inversion and unrestricted sharing."""

from itertools import combinations, permutations
from operator import or_

MASK = 255
INPUTS = (0, 0b10101010, 0b11001100, 0b11110000)


def canonical(table):
    return min(table, table ^ MASK)


def _input_images():
    """All 3! * 2^3 lossless input renamings, as bit masks per signal."""
    images = [[] for _ in range(128)]
    for order in permutations(range(3)):
        rows = [sum(((x >> j) & 1) << k for k, j in enumerate(order)) for x in range(8)]
        for flip in range(8):
            bits = [1 << (r ^ flip) for r in rows]
            tables = [0]
            for bit in bits[:7]:  # canonical truth tables have a zero high bit
                tables += [t | bit for t in tables]
            for i, t in enumerate(tables):
                images[i].append(1 << canonical(t))
    return images


def synthesize(allow_xor):
    """Breadth first search modulo free NOT and permutations of signed inputs."""
    images = _input_images()
    inputs = tuple(map(canonical, INPUTS))
    costs = {t: 0 for t in inputs}
    # A renaming preserves gate costs. Apply the same renaming to every signal
    # in a state, since shared intermediate results must stay compatible.
    initial = sum(1 << t for t in inputs)
    frontier = [(inputs, [initial] * len(images[0]))]
    counts = [1]
    while frontier:
        expansions = []
        for state, orbit in frontier:
            outputs = set()
            for a, b in combinations(state, 2):
                # Both operands have bit 7 clear, so all outputs here are canonical.
                outputs.update((a & b, a & ~b, ~a & b, a | b))
                if allow_xor:
                    outputs.add(a ^ b)
            outputs.difference_update(state)
            expansions.append((state, orbit, outputs))
            for t in outputs:
                if t not in costs:
                    for bit in images[t]:
                        costs[bit.bit_length() - 1] = len(counts)
                    if len(costs) == 128:
                        return [costs[canonical(i)] for i in range(256)], counts
        # Never materialize a terminal layer once all costs are known.
        following = []
        seen = set()
        for state, orbit, outputs in expansions:
            for t in outputs:
                # The first renaming is the identity. Track every member to
                # preserve exact frontier counts, expanding only one per orbit.
                if (orbit[0] | (1 << t)) in seen:
                    continue
                child = list(map(or_, orbit, images[t]))
                seen.update(child)
                following.append((state + (t,), child))
        counts.append(len(seen))
        frontier = following
    raise RuntimeError("incomplete basis")


def experiment(allow_xor):
    costs, layers = synthesize(allow_xor)
    return dict(
        basis="all binary" if allow_xor else "AND with free NOT",
        parity=costs[150],
        maximum=max(costs),
        histogram=[costs.count(i) for i in range(max(costs) + 1)],
        frontier=layers,
        costs=costs,
    )
