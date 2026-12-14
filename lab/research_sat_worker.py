"""Isolated SAT computation. Only canonical clauses and a bound enter this process."""

import json
import sys

import replay
import sat


def measure(clauses, bound):
    h, tree = sat.adaptive(clauses)
    b = len(sat.coverage(clauses))
    if len(sat.fixed(clauses)) != b:
        raise ValueError("fixed-set solvers disagree")
    result = {"h": h, "tree": tree, "b": b}
    if bound:
        replay.check_violation(clauses, result, bound)
    return result


if __name__ == "__main__":
    try:
        result = measure(*json.load(sys.stdin))
    except ValueError:
        result = {"failure": "checker_disagreement"}
    print(json.dumps(result))
