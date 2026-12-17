"""Small independent replay of the triangle parity argument, not an asymptotic proof."""
from itertools import combinations, product


def triangle_cnf(m):
    edges = list(combinations(range(m), 2))
    index = {edge: i + 1 for i, edge in enumerate(edges)}
    clauses = []
    for triple in combinations(range(m), 3):
        ids = [index[e] for e in combinations(triple, 2)]
        for bits in product((0, 1), repeat=3):
            if sum(bits) % 2:
                clauses.append(tuple(-i if b else i for i, b in zip(ids, bits)))
    return edges, clauses


def replay(m):
    if m not in (3, 4, 5):
        raise ValueError("small audit only")
    edges, clauses = triangle_cnf(m)
    full = (1 << len(edges)) - 1
    # Enumerate the CNF directly. Do not assume that the solutions are cuts.
    solutions = [x for x in range(full + 1)
                 if all(any(bool(x & (1 << (abs(v)-1))) == (v > 0) for v in clause)
                        for clause in clauses)]
    cuts = {sum((labels[i] ^ labels[j]) << k for k, (i, j) in enumerate(edges))
            for labels in product((0, 1), repeat=m)}
    if set(solutions) != cuts or len(solutions) != 1 << (m - 1):
        raise AssertionError("cut characterization failed")

    # For each possible prefix EDGE SET, find the least distance between
    # distinct full solutions, measured on the unprocessed edges only.
    differences = {x ^ y for x, y in combinations(solutions, 2)}
    distance = [min((diff & (full ^ prefix)).bit_count() for diff in differences)
                for prefix in range(full + 1)]
    transitions = [0] * (m - 1)
    minimum = [len(solutions)] * (m - 1)
    for prefix in range(full):
        width = len({x & prefix for x in solutions})
        for i in range(len(edges)):
            if prefix & (1 << i):
                continue
            after = distance[prefix | (1 << i)]
            if after == distance[prefix]:
                continue
            if distance[prefix] != after + 1 or width < 1 << (m - after - 2):
                raise AssertionError((m, prefix, i, after, width))
            transitions[after] += 1
            minimum[after] = min(minimum[after], width)
    if not all(transitions):
        raise AssertionError("untested repair budget")
    return dict(vertices=m, edges=len(edges), clauses=len(clauses),
                solutions=len(solutions), prefix_sets=full + 1,
                transitions=transitions, minimum_forced_prefixes=minimum)


def check():
    return [replay(m) for m in (3, 4, 5)]


if __name__ == "__main__":
    import json

    print(json.dumps(check(), indent=2))
