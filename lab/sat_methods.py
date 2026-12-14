"""Scripted proposals, mounted only for the originating SAT research roles."""

from itertools import combinations, product


def constant_cover(width):
    """Find the smallest constant assignment family covering all outside sign patterns."""
    patterns = [p for n in range(width - 2) for p in product((0, 1), repeat=n)]
    for size in (1, 2):
        for bits in combinations((0, 1), size):
            if all(any(bit not in pattern for bit in bits) for pattern in patterns):
                return list(bits)
    return None


def proposals(kind, data):
    if kind == "propose":
        return [
            {
                "id": "hit-clause-triples",
                "obstacle": "Recognize a qualifying fixed set without enumerating assignments.",
                "inputs": "CNF, fixed set of variables",
                "hypotheses": [
                    "Distinct variables per clause, restriction without propagation."
                ],
                "rule": "Hit every three-variable subset of every clause. Falsifying selected literals exposes any missed triple.",
                "output": "Candidate characterization of a qualifying fixed set.",
                "limits": "An adaptive path may delete clauses without touching every triple.",
            }
        ]
    if kind == "repair":
        return [
            {
                "id": "cover-triples-by-paths",
                "obstacle": "Convert adaptive paths to a fixed set.",
                "inputs": "Qualifying height-h query tree and k complete assignments.",
                "parameters": {
                    "test": "outside-false-v1",
                    "constant_answers": constant_cover(4),
                },
                "hypotheses": [
                    "For every triple in each clause, some assignment falsifies all literals outside that triple in that clause."
                ],
                "rule": "Take the union of queried variables on these paths. A path falsifying the outside literals must query the triple or leave it intact.",
                "output": "Candidate fixed set of size at most kh.",
                "example": "At width four, the two constant assignments cover every outside literal.",
                "limits": "Check coverage again if the width or allowed signs change.",
                "gap": "Independent review and Lean pending.",
            }
        ]
    if kind == "proof" and data.get("family") == "core-pair":
        return [
            {
                "id": "active-core-clauses",
                "obstacle": "Lower bound adaptive query cost by averaging over active clauses.",
                "hypotheses": [
                    "Each five-clause has two core variables and three private variables."
                ],
                "rule": "Falsify private literals, sample fair core bits and count active clauses and their incident core variables.",
                "output": "Candidate lower bound (m + v)/4 on h.",
                "claims": ["core-pair-v1"],
            }
        ]
    return []
