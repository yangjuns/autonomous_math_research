"""Replay the two fixed policies with held-out seeds and a connected counterexample."""
from itertools import product
from statistics import median
from time import perf_counter

from tools.branch_policy import CONTROLS, random_formula, solve
from tools.three_sat import decide


def trap(n):
    clauses = list(product((1, -1), (2, -2), (3, -3)))
    clauses += [(-4, a, b) for a, b in product((5, -5), (6, -6))]
    clauses.append((-4, 1, 7 + 2*n))
    for i in range(n):
        x, p, q = 7+i, 7+n+i, 7+2*n+i
        clauses.extend([(4, x, p), (4, -x, -p), (x, q, q+1)])
    return clauses


def check(rounds=1):
    seeds = range(2000, 2064)
    truth = [decide(random_formula(seed), frequent=True)["sat"] for seed in seeds]
    pair = ("product", "tuned")
    totals, times = {}, {rule: [] for rule in pair}
    for turn in range(rounds):
        for rule in pair if turn % 2 == 0 else pair[::-1]:
            start = perf_counter()
            results = [solve(random_formula(seed), CONTROLS[rule]) for seed in seeds]
            if [sat for sat, _ in results] != truth:
                raise ValueError("wrong verdict")
            counts = [n for _, n in results]
            if totals.setdefault(rule, counts) != counts:
                raise ValueError("non-repeatable counts")
            times[rule].append(perf_counter() - start)
    for n in range(3, 10):
        rows = [solve(trap(n), CONTROLS[rule], limit=4096) for rule in pair]
        if rows != [(False, 6), (False, 3*2**n + 1)]:
            raise ValueError("counterexample changed")
    report = dict(sat=sum(truth), splits=[sum(totals[rule]) for rule in pair], trap=rows)
    if rounds > 1:
        report["median_seconds"] = [median(times[r]) for r in pair]
    return report


if __name__ == "__main__":
    print(check(5))
