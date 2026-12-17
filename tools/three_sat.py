"""Exact 3-SAT decision by ordered splitting, with optional residual reuse."""

from collections import Counter
from itertools import combinations, product

from lab.sat import canonical, restrict, variables


def decide(clauses, reuse=True, *, frequent=False):
    f = canonical(clauses)
    if any(len(c) > 3 for c in f):
        raise ValueError("expected width at most three")
    # The dense transition table can use quadratic space on very large inputs.
    if len(f) > 1024:
        return _sparse(f, reuse, frequent)

    # One bit per distinct residual clause, including the empty clause at bit 0.
    # Number by smallest variable so the first active clause gives the split.
    residuals = {s for c in f for n in range(1, len(c) + 1) for s in combinations(c, n)}
    ordered = [()] + sorted(residuals, key=lambda c: (min(map(abs, c)), c))
    bits = {c: 1 << i for i, c in enumerate(ordered)}
    unit_or_empty = 1
    first = [0]
    occurrences, opposite = {}, {}
    shorten = {}
    for c in ordered[1:]:
        bit = bits[c]
        first.append(min(map(abs, c)))
        if len(c) == 1:
            unit_or_empty |= bit
        for i, literal in enumerate(c):
            x = abs(literal)
            occurrences[x] = occurrences.get(x, 0) | bit
            opposite[-literal] = opposite.get(-literal, 0) | bit
            shorten.setdefault(-literal, {})[bit] = bits[c[:i] + c[i + 1 :]]

    def assign(rest, literal):
        # Satisfied clauses vanish. Only active clauses with the opposite
        # literal are reinserted, and OR merges identical shortened clauses.
        result = rest & ~occurrences[abs(literal)]
        active = rest & opposite.get(literal, 0)
        while active:
            bit = active & -active
            result |= shorten[literal][bit]
            active ^= bit
        return result

    failed = set()
    splits = hits = 0

    def search(rest):
        nonlocal splits, hits
        while unit := rest & unit_or_empty:
            if unit & 1:
                return False
            rest = assign(rest, ordered[(unit & -unit).bit_length() - 1][0])
        if not rest:
            return True
        if reuse and rest in failed:
            hits += 1
            return False
        splits += 1
        if frequent:
            x = max(occurrences, key=lambda v: ((rest & occurrences[v]).bit_count(), -v))
        else:
            x = first[(rest & -rest).bit_length() - 1]
        if search(assign(rest, -x)) or search(assign(rest, x)):
            return True
        if reuse:
            failed.add(rest)
        return False

    return dict(sat=search(sum(bits[c] for c in f)), splits=splits, hits=hits)


def _sparse(f, reuse, frequent):
    failed = set()
    splits = hits = 0

    def search(rest):
        nonlocal splits, hits
        while rest:
            if not rest[0]:
                return False
            unit = next((c[0] for c in rest if len(c) == 1), None)
            if unit is None:
                break
            rest = restrict(rest, unit)
        if not rest:
            return True
        if reuse and rest in failed:
            hits += 1
            return False
        splits += 1
        if frequent:
            counts = Counter(abs(v) for clause in rest for v in clause)
            x = min(counts, key=lambda v: (-counts[v], v))
        else:
            x = variables(rest)[0]
        if search(restrict(rest, -x)) or search(restrict(rest, x)):
            return True
        if reuse:
            failed.add(rest)
        return False

    return dict(sat=search(f), splits=splits, hits=hits)


def parity(a, b, c):
    # Forbid the four odd assignments, so c = a XOR b.
    return [
        (i * a, j * b, k * c)
        for i, j, k in product((1, -1), repeat=3)
        if i * j * k == -1
    ]


def chains(n, disagree=True):
    """Two running parities of the same n inputs, with prescribed outputs."""
    clauses = []
    for initial in (n + 1, 2 * n + 2):
        clauses.append((-initial,))
        for i in range(1, n + 1):
            clauses.extend(parity(initial + i - 1, i, initial + i))
        clauses.append(((initial + n) * (1 if disagree and initial == n + 1 else -1),))
    return clauses


def distinct(n):
    """Connected instances retaining all first n choices in the residual."""
    z = 2 * n + 1
    clauses = [
        (a * z, b * (z + 1), c * (z + 2)) for a, b, c in product((1, -1), repeat=3)
    ]
    for i in range(1, n + 1):
        clauses.extend(parity(i, n + i, z))
    return clauses


def experiment(n):
    return {
        "inputs": n,
        "plain": decide(chains(n), False),
        "memo": decide(chains(n)),
        "control": decide(chains(n, False)),
        "distinct": decide(distinct(n)),
    }
