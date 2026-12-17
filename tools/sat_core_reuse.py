"""A local 3-SAT experiment with a reusable resolution certificate.

From (C or x) and (C or not x), derive C. Every model of the two
parents satisfies C regardless of x. Only subclauses are produced, so
each original triple contributes at most eight distinct clauses to the
closure. A derivation of the empty clause rules out *every* residual
retaining its input leaves. Failure to derive it says nothing about SAT.
"""

from lab.sat import canonical
from tools.three_sat import decide


def refutation(clauses):
    """Return (clause, pivot) steps ending in (), or None if inconclusive.

    A zero pivot identifies an input leaf. Steps are in dependency order.
    """
    formula = canonical(clauses)
    if any(len(c) > 3 for c in formula):
        raise ValueError("expected width at most three")

    known = {c: 0 for c in formula}
    pending = list(formula)
    while pending and () not in known:
        c = pending.pop()
        for i, literal in enumerate(c):
            rest = c[:i] + c[i + 1 :]
            if rest not in known and tuple(sorted((*rest, -literal))) in known:
                known[rest] = abs(literal)
                pending.append(rest)
    if () not in known:
        return None

    proof = {}

    def collect(c):
        pivot = known[c]
        if pivot:
            for sign in (-pivot, pivot):
                collect(tuple(sorted((*c, sign))))
        proof[c] = pivot

    collect(())
    return tuple(proof.items())


def solve(clauses):
    """Report the proof separately from splits in the fallback search."""
    formula = canonical(clauses)
    proof = refutation(formula)
    if proof is not None:
        return dict(sat=False, splits=0, hits=0, proof=proof)
    return dict(**decide(formula, frequent=True), proof=None)
