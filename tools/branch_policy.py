"""Offline scoring of data-only branching policies on three fixed 3-SAT sets."""

import json
from itertools import combinations
from random import Random

from lab.providers import integer, parse
from lab.sat import canonical
from tools.three_sat import decide

QUESTIONS = tuple(
    goal + "result 是八个权重的 JSON 数组字符串，按题面特征顺序，每项为 −100 到 100 的整数。"
    for goal in (
        "寻找优先触发单位传播的权重。考虑二元子句的符号分布，兼顾初始全三元时的排序。",
        "寻找兼顾正反两个分支的权重。考察不同长度子句中正负出现的交叉作用。",
        "寻找适合高对称三角形约束的权重。考虑大量变量同分时怎样用剩余特征打破并列。",
        "寻找对混合样本稳健的权重。考虑降低高频但符号单一的变量优先级，避免个别困难例拖累总分。",
    )
)
CONTROLS = {
    "first": (0, 0, 0, 0, 0, 0, 0, 0),
    "frequent": (1, 1, 0, 0, 0, 0, 0, 0),
    "binary": (2, 1, 0, 0, 0, 0, 0, 0),
    "balanced": (0, 0, 0, 0, 1, 0, 0, 0),
    "product": (0, 0, 0, 0, 0, 4, 1, 2),
    "tuned": (0, 0, 0, 0, 0, 49, 1, 7),
}
LIMIT = 1024
BASELINE = (178, 141, 179)


def random_formula(seed):
    rng = Random(seed)
    clauses = set()
    while len(clauses) < 121:
        clauses.add(tuple(x * rng.choice((-1, 1)) for x in sorted(rng.sample(range(1, 29), 3))))
    return sorted(clauses)


def triangle_cycle(k):
    # Edge variables of the join of K3 and Ck. Forbid monochromatic triangles.
    pairs = [e for e in combinations(range(k + 3), 2) if e[0] < 3 or e[1] - e[0] in (1, k - 1)]
    rng = Random(37 * k)
    rng.shuffle(pairs)
    ids = {e: x * rng.choice((-1, 1)) for x, e in enumerate(pairs, 1)}
    return [
        tuple(sign * ids[e] for e in combinations(t, 2))
        for t in combinations(range(k + 3), 3)
        if all(e in ids for e in combinations(t, 2))
        for sign in (-1, 1)
    ]


def suite():
    # First 8 UNSAT and 8 SAT seeds with 20..50 splits for both reference rules.
    for seed in (42, 43, 51, 65, 73, 81, 84, 128):
        yield 0, random_formula(seed), False
    for seed in (5, 38, 89, 104, 118, 313, 353, 365):
        yield 0, random_formula(seed), True
    for seed in range(1000, 1016):
        yield 1, random_formula(seed), seed - 1000 not in (3, 4, 6, 9, 11, 12)
    for k in range(3, 9):
        yield 2, triangle_cycle(k), k % 2 == 0


def solve(clauses, weights, limit=LIMIT):
    """Use the same residual sets, unit closure and UNSAT cache as three_sat.decide."""
    failed = set()
    splits = 0

    def assign(f, lit):
        return frozenset(c - {-lit} if -lit in c else c for c in f if lit not in c)

    def search(f):
        nonlocal splits
        while f:
            shortest = min(f, key=len)
            if not shortest:
                return False
            if len(shortest) > 1:
                break
            f = assign(f, next(iter(shortest)))
        if not f:
            return True
        if f in failed:
            return False
        if splits >= limit:
            raise OverflowError("per-instance split limit")
        splits += 1
        counts = {}
        for c in f:
            for lit in c:
                row = counts.setdefault(abs(lit), [0, 0, 0, 0])
                row[2 * (len(c) - 2) + (lit < 0)] += 1

        def score(x):
            a, b, c, d = counts[x]
            features = (a + b, c + d, min(a, b), min(c, d), min(a + c, b + d),
                        a * b, c * d, a * d + b * c)
            return sum(w * t for w, t in zip(weights, features)), -x

        x = max(counts, key=score)
        if search(assign(f, -x)) or search(assign(f, x)):
            return True
        failed.add(f)
        return False

    sat = search(frozenset(map(frozenset, canonical(clauses))))
    return sat, splits


def evaluate(weights, *, reference=None):
    groups = [0, 0, 0]
    for group, f, expected in suite():
        sat, splits = solve(f, weights)
        if sat != expected:
            raise ValueError("wrong verdict")
        if reference is not None:
            ref = decide(f, frequent=reference)
            if (ref["sat"], ref["splits"]) != (sat, splits):
                raise AssertionError("reference mismatch")
        groups[group] += splits
    return groups


def check():
    reference = {"first": False, "frequent": True}
    scores = {
        name: evaluate(w, reference=reference.get(name))
        for name, w in CONTROLS.items()
    }
    if tuple(min(scores.values(), key=sum)) != BASELINE:
        raise AssertionError("baseline changed")
    return scores


def review(index, response):
    try:
        integer(index, 0, len(QUESTIONS) - 1)
        text = response["text"]
        if not isinstance(text, str) or len(text) > 65536:
            raise ValueError
        obj = parse(text)
        if (not isinstance(obj, dict) or set(obj) != {"result", "argument", "gap"}
                or any(not isinstance(v, str) or not v.strip() for v in obj.values())
                or len(obj["result"]) > 256):
            raise ValueError
        raw = parse(obj["result"])
        if not isinstance(raw, list) or len(raw) != 8:
            raise ValueError
        weights = tuple(integer(v, -100, 100) for v in raw)
    except (TypeError, KeyError, ValueError, RecursionError, OverflowError):
        return {"passed": False, "improved": False, "reason": "invalid policy"}
    try:
        groups = evaluate(weights)
    except (ValueError, OverflowError) as exc:
        return {"passed": False, "improved": False, "reason": str(exc)}
    passed = (
        100 * sum(groups) <= 95 * sum(BASELINE)
        and all(10 * n <= 11 * b for n, b in zip(groups, BASELINE))
    )
    return {
        "passed": passed,
        "improved": passed,
        "value": sum(groups),
        "baseline": sum(BASELINE),
        "family": "branch_policy",
        "groups": groups,
        "weights": list(weights),
    }


if __name__ == "__main__":
    print(json.dumps(check()))
