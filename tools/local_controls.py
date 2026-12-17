"""Generate local witnesses before considering a remote finite search.

Run python3 -m tools.local_controls. Add --batch KEY to recheck an archived
scale trial and select stronger witnesses. No provider calls or budget changes.
These cases are specific to the parameters in scale_trials, not general solvers.
"""

import json
from itertools import combinations, product
from random import Random

from tools.scale_trials import TASKS, review


def sat(n, m):
    if not (8 <= n <= 12 and 2 * n + 2 <= m <= 2 * n + 5):
        raise ValueError("outside the calibrated test range")
    # The eight sign patterns make (1, n-1, n) contradictory. Splitting on
    # 1 first reduces the frequencies of both late variables from 8 to 4.
    # Different links for each sign prevent immediate exact cache reuse.
    rows = [[i, (n - 1) * j, n * k] for i, j, k in product((-1, 1), repeat=3)]
    rows += [[1, 2, 3], [-1, 2, 4]]
    triples = list(combinations(range(2, n - 1), 3))
    rng = Random(1)
    while len(rows) < m:
        row = [x * rng.choice((-1, 1)) for x in rng.choice(triples)]
        if row not in rows:
            rows.append(row)
    return rows


def coloring(n):
    """Start from one edge-critical seed per residue and Hajós-join more K4s."""
    p = (9, 4, 11)[n % 3]
    if n < p:
        raise ValueError("outside the family")
    if p == 4:
        edges = [list(e) for e in combinations(range(4), 2)]
    elif p == 9:
        edges = [
            [1, 5],
            [0, 1],
            [0, 6],
            [3, 5],
            [0, 5],
            [1, 8],
            [0, 7],
            [4, 5],
            [1, 2],
            [6, 8],
            [2, 4],
            [3, 8],
            [4, 6],
            [2, 8],
            [2, 7],
            [3, 7],
        ]
    else:
        edges = [
            [4, 5],
            [5, 9],
            [6, 7],
            [2, 6],
            [3, 4],
            [0, 2],
            [3, 8],
            [2, 7],
            [6, 9],
            [0, 4],
            [2, 9],
            [3, 6],
            [0, 8],
            [4, 8],
            [1, 5],
            [8, 10],
            [1, 7],
            [1, 10],
            [7, 10],
        ]
    for first in range(p, n, 3):
        # Only u increases its degree. The three new vertices all have degree 3.
        u = next(v for v in range(first) if sum(v in e for e in edges) == 3)
        edge = next(e for e in edges if u in e)
        edges.remove(edge)
        v = sum(edge) - u
        a, b, c = range(first, first + 3)
        edges.extend([[u, b], [u, c], [v, a], [a, b], [b, c], [a, c]])
    return edges


def cycle(n):
    """Balanced cliques meeting at zero. A two-edge switch preserves degrees."""
    if n < 7:
        raise ValueError("need two blocks of size at least three")
    k = (n - 1) // 2
    blocks = [range(k + 1), [0, *range(k + 1, n)]]
    cut = [list(e) for block in blocks for e in combinations(block, 2)]
    ring = [e[:] for e in cut if e not in ([1, 2], [k + 1, k + 2])]
    ring.extend([[1, k + 1], [2, k + 2]])
    return [cut, ring]


def subset(n, target):
    if not 7 <= n <= 11:
        raise ValueError("unsupported size")
    # These small weights realize [0, r] without holes.
    small = [1, 2, 4, 8, *range(9, n + 2)]
    r = sum(small)
    # One of x, y, plus the small weights, covers [T-2r-2, T-1].
    # All single large weights have sum <= T-1 even with all small
    # weights. By complementation any two give at least T+1.
    x, y, z = target - r - 1, target - 2 * r - 2, 2 * r + 3
    weights = small + [x, y, z]
    if not (target >= 3 * r + 4 and len(set(weights)) == n and min(weights) > 0):
        raise ValueError("unsupported parameters")
    return sorted(weights)


def circuit(counts):
    """Accept one to three distinct Hamming weights in 0..6."""
    counts = tuple(sorted(set(counts)))
    if not 1 <= len(counts) <= 3 or not all(c in range(7) for c in counts):
        raise ValueError("expected one to three distinct weights between 0 and 6")
    gates = []

    def gate(op, x, y):
        gates.append([op, x, y])
        return 6 + len(gates)

    def add(x, y, z):
        p = gate("xor", x, y)
        return gate("xor", p, z), gate("or", gate("and", x, y), gate("and", p, z))

    a, b = add(1, 2, 3)
    c, d = add(4, 5, 6)
    low = gate("xor", a, c)
    carry = gate("and", a, c)
    # Weight = low + 2*(b + d + carry).
    if len(counts) == 1:
        weight = counts[0]
        target = weight // 2
        x, y, z = (b, d, carry) if target < 2 else (-b, -d, -carry)
        if target in (0, 3):
            match = gate("and", gate("and", -x, -y), -z)
        else:
            # Exactly one iff odd parity and the first two are not both set.
            odd = gate("xor", gate("xor", x, y), z)
            match = gate("and", odd, -gate("and", x, y))
        gate("and", low if weight % 2 else -low, match)
        return gates

    wires = (low, *add(b, d, carry))

    def literals(weight):
        return [v if weight >> i & 1 else -v for i, v in enumerate(wires)]

    # Two binary words match iff the common bits agree with the first
    # and the differing bits are either all unchanged or all inverted.
    fixed, flipped = [], []
    for x, y in zip(literals(counts[0]), literals(counts[1])):
        (fixed if x == y else flipped).append(x)
    fixed.extend(-gate("xor", flipped[0], v) for v in flipped[1:])
    result = gate("and", *fixed)
    if len(counts) == 3:
        x, y, z = literals(counts[2])
        gate("or", result, gate("and", x, gate("and", y, z)))
    return gates


def clique(n, k, edges):
    # A switch away from the bridge breaks both k-cliques and preserves degrees.
    left = list(combinations(range(k), 2))
    right = list(combinations(range(k, 2 * k), 2))
    original = left + right + [(0, k)]
    if n > 2 * k:
        original += [(0, 2 * k)] + [(v, v + 1) for v in range(2 * k, n - 1)]
    if len(original) != edges:
        raise ValueError("unexpected edge count")
    switched = [e for e in original if e not in ((1, 2), (k + 1, k + 2))]
    switched += [(1, k + 1), (2, k + 2)]
    return [original, switched]


GENERATORS = {f.__name__: f for f in (sat, coloring, cycle, clique, subset, circuit)}


def replay():
    """Recompute the signed local scores using the same serialized input as remote work."""
    for index, (_, check, args, baseline) in enumerate(TASKS):
        witness = GENERATORS[check.__name__](*args)
        response = {"text": json.dumps({"result": json.dumps(witness)})}
        result = review(index, response)
        if not result["passed"]:
            raise ValueError(f"invalid local control at {index}")
        score = result["value"] if baseline >= 0 else -result["value"]
        yield {
            "index": index,
            "family": check.__name__,
            "baseline": baseline,
            "score": score,
            "improved": result["improved"],
            "witness": witness,
        }


def compare(key):
    """Read only settled, hash-checked responses. Keep the original approval intact."""
    import funding
    from lab.store import digest
    from tools.scale_trials import QUESTIONS

    folder, plan = funding.load(funding.ROOT, key)
    if not plan.get("scale") or plan["questions"] != list(QUESTIONS):
        raise ValueError("trial has different questions")
    summary = funding.read(folder / "summary.json")
    dispatch = funding.read(folder / "dispatch.json")
    for local, answer, check in zip(
        replay(), summary["answers"], summary["checks"], strict=True
    ):
        index = local["index"]
        if dispatch[answer["operation"]] != index:
            raise ValueError("question mismatch")
        selected = dict(local, source="local", best_score=local["score"])
        if answer["state"] != "unverified":
            yield dict(selected, outcome="incomplete")
            continue
        object_id = answer["result"]
        if (
            not isinstance(object_id, str)
            or len(object_id) != 64
            or any(c not in "0123456789abcdef" for c in object_id)
        ):
            raise ValueError("invalid response identifier")
        data = (folder / "trial/objects" / object_id).read_bytes()
        if digest(data) != object_id:
            raise ValueError("changed response")
        response = json.loads(data)
        if review(index, response) != check:
            raise ValueError("changed check")
        if not check["passed"]:
            yield dict(selected, outcome="not accepted")
            continue
        score = check["value"] if local["baseline"] >= 0 else -check["value"]
        selected["remote_score"] = score
        if score > local["score"]:
            witness = json.loads(json.loads(response["text"])["result"])
            selected.update(
                source="remote", best_score=score, witness=witness, outcome="better"
            )
        else:
            selected["outcome"] = "tied" if score == local["score"] else "worse"
        yield selected


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--batch", help="compare an existing local trial by its frozen key"
    )
    args = parser.parse_args()
    print(json.dumps(list(compare(args.batch) if args.batch else replay())))
