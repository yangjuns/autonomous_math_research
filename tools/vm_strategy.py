"""Bounded 3-SAT tool for VM agents. Model responses select data, never code.

Each session chooses two distinct switching rules, observing the first replay
before selecting the second. Finite split counts are not complexity bounds.
This module is copied to the VM by itself and uses only the standard library.
"""

import json
import re
from itertools import product
from random import Random


RULES = (
    ("binary_count", 2), ("binary_count", 6), ("binary_count", 10),
    ("binary_percent", 15), ("binary_percent", 30), ("binary_percent", 50),
    ("depth", 1), ("depth", 2), ("depth", 4),
    ("low_occurrences", 2), ("low_occurrences", 3), ("low_occurrences", 4),
)


FRESH_COUNT = 20


def _trap(n, index, extra=0):
    # Relabel and flip variables bijectively to perturb ties and branch order.
    rows = list(product((1, -1), (2, -2), (3, -3)))
    rows.extend((-4, a, b) for a, b in product((5, -5), (6, -6)))
    rows.append((-4, 1, 7 + 2 * n))
    for i in range(n):
        x, p, q = 7 + i, 7 + n + i, 7 + 2 * n + i
        rows.extend([(4, x, p), (4, -x, -p), (x, q, q + 1)])
        for j in range(extra):
            u = 8 + 3*n + 2*(extra*i+j)
            rows.append((x, u, u+1))
    if not index:
        return rows
    rng = Random(11000 + index)
    labels = list(range(1, 8 + 3 * n + 2*n*extra))
    rng.shuffle(labels)
    mapping = {i: x * rng.choice((-1, 1)) for i, x in enumerate(labels, 1)}
    return [tuple(mapping[abs(x)] if x > 0 else -mapping[-x] for x in c) for c in rows]


def _cases(index, sizes=(4, 6), extra=0):
    for size in sizes:
        yield _trap(size, index, extra)
    for seed in range(4):
        rng = Random(12000 + 4 * index + seed)
        rows = set()
        while len(rows) < 94:
            rows.add(tuple(x * rng.choice((-1, 1)) for x in sorted(rng.sample(range(1, 23), 3))))
        yield sorted(rows)


def _solve(rows, rule):
    """Match branch_policy's propagation, full residual cache and tie break."""
    failed = set()
    splits = 0

    def assign(f, lit):
        return frozenset(c - {-lit} if -lit in c else c for c in f if lit not in c)

    def search(f, depth):
        nonlocal splits
        while f:
            c = min(f, key=len)
            if not c:
                return False
            if len(c) > 1:
                break
            f = assign(f, next(iter(c)))
        if not f:
            return True
        if f in failed:
            return False
        if splits >= 2048:
            raise OverflowError("split limit")
        splits += 1
        counts = {}
        binary = 0
        for c in f:
            binary += len(c) == 2
            for lit in c:
                count = counts.setdefault(abs(lit), [0, 0, 0, 0])
                count[2 * (len(c) - 2) + (lit < 0)] += 1

        def choose(t):
            def score(x):
                a, b, c, d = counts[x]
                return (t * a + c) * (t * b + d), -x
            return max(counts, key=score)

        x = choose(7)
        metric, threshold = rule
        if (metric == "base"
                or (metric == "binary_count" and binary >= threshold)
                or (metric == "binary_percent" and binary * 100 >= len(f) * threshold)
                or (metric == "depth" and depth >= threshold)
                or (metric == "low_occurrences" and sum(counts[x]) <= threshold)):
            x = choose(2)
        if search(assign(f, -x), depth + 1) or search(assign(f, x), depth + 1):
            return True
        failed.add(f)
        return False

    return search(frozenset(map(frozenset, rows)), 0), splits


def _replay(cases, rule, truth):
    rows = [_solve(c, rule) for c in cases]
    if [sat for sat, _ in rows] != truth:
        raise ValueError("inconsistent SAT verdict")
    return [n for _, n in rows]


def _experiment(index, *, fresh=False, stress=False):
    if type(index) is not int or not 0 <= index < (FRESH_COUNT if fresh else 10):
        raise ValueError("bad shard")
    if stress:
        cases = list(_cases(index+300, (4, 5), 1 + index%2))
    else:
        cases = list(_cases(index+100, (3, 5)) if fresh else _cases(index))
    base = [_solve(c, ("base", 0)) for c in cases]
    truth = [sat for sat, _ in base]
    if any(truth[:2]):
        raise ValueError("lost contradiction")
    report = dict(index=index, sat=truth, base=[n for _, n in base],
                  tuned=_replay(cases, ("tuned", 0), truth), trials=[])
    return cases, report


def _trial(cases, report, action):
    if (type(action) is not int or not 0 <= action < len(RULES)
            or any(t["action"] == action for t in report["trials"])):
        raise ValueError("expected unused rule number")
    counts = _replay(cases, RULES[action], report["sat"])
    report["trials"].append(dict(action=action, splits=counts))


def _holdout(index, report, stress):
    # Only score new inputs after the last choice. Never send them to the model.
    cases = list(_cases(400 + index, (6, 7), 1 + index%2) if stress else _cases(200 + index, (7, 8)))
    base = [_solve(c, ("base", 0)) for c in cases]
    truth = [sat for sat, _ in base]
    report["holdout"] = dict(
        sat=truth, base=[count for _, count in base],
        fixed=_replay(cases, RULES[10], truth),
        selected=_replay(cases, RULES[report["trials"][-1]["action"]], truth),
    )


def run_agent(index, ask, *, fresh=False, stress=False):
    cases, report = _experiment(index, fresh=fresh, stress=stress)
    sizes = "4,5 with extra clauses" if stress else "3,5" if fresh else "4,6"
    goal = (
        f"Shard {index}. Minimize 3-SAT branch counts on two connected traps ({sizes} gadgets) "
        "then four random cases. Aim to match or beat base on traps and improve random totals. "
        "Tuned favors binary clauses more than base. Start tuned at each decision, switch to "
        "base for that decision if the condition holds. IDs 0,1,2: binary clause count >= "
        "2,6,10 respectively. IDs 3,4,5: binary percentage >= 15,30,50. IDs 6,7,8: depth "
        ">= 1,2,4. IDs 9,10,11: tuned variable occurrences <= 2,3,4. "
    )
    for attempt in range(6 if stress else 3):
        feedback = json.dumps(report, separators=(",", ":"))
        prompt = (goal if not attempt else "Use the latest tool results to try a different rule. ")
        used = {t["action"] for t in report["trials"]}
        allowed = [i for i in range(len(RULES)) if i not in used]
        prompt += feedback + ' Reply ONLY with JSON {"action":N}. Allowed N: ' + json.dumps(allowed)
        answer = ask(prompt)
        if type(answer) is not str or len(answer) > 512:
            raise ValueError("invalid model output")
        match = re.fullmatch(r'\s*\{\s*"action"\s*:\s*([0-9]|1[01])\s*\}\s*', answer)
        if not match or int(match[1]) not in allowed:
            continue
        _trial(cases, report, int(match[1]))
        if len(report["trials"]) == (5 if stress else 2):
            if fresh:
                _holdout(index, report, stress)
            return report
    raise ValueError("insufficient valid model actions")


def verify_agent(index, result, *, fresh=False, stress=False):
    """Allow only a canonical replay of both model-selected trials."""
    try:
        if type(result) is not dict or type(result.get("trials")) is not list or len(result["trials"]) != (5 if stress else 2):
            return False
        cases, rebuilt = _experiment(index, fresh=fresh, stress=stress)
        for trial in result["trials"]:
            _trial(cases, rebuilt, trial["action"])
        if fresh:
            _holdout(index, rebuilt, stress)
        return json.dumps(result, sort_keys=True, allow_nan=False) == json.dumps(rebuilt, sort_keys=True)
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        return False
