"""Finite coverage experiments on four cyclic sets; no inference from sampling."""
from itertools import combinations
from math import comb
import json

FRESH_COUNT = 20


def evaluate(index, action):
    if type(index) != int or not 0 <= index < FRESH_COUNT or type(action) != int or not 0 <= action < 12:
        raise ValueError("invalid experiment")
    n, t = 12 + index // 4, 2 + index % 4
    # Translate four consecutive positions. Fix the first block at zero.
    offsets = (0, 1 + action // 4, n // 2 - 1 + action % 4, n - 2)
    blocks = [frozenset((j + k) % n for k in range(4)) for j in offsets]
    counts = [0] * 5
    for mask in combinations(range(n), t):
        hits = sum(len(block.intersection(mask)) >= 2 for block in blocks)
        counts[hits] += 1
    return dict(action=action, offsets=list(offsets), observations=counts,
                covered=comb(n,t)-counts[0])


def run_agent(index, ask):
    n, t = 12 + index // 4, 2 + index % 4
    trials = []
    for turn in range(2):
        allowed = [k for k in range(12) if k not in [r["action"] for r in trials]]
        prompt = (f"On a cycle of {n} positions maximize the number of size-{t} masks "
                  "hitting at least two positions in any one of four length-4 arcs. "
                  f"Arc starts: 0, 1+floor(a/4), {n//2-1}+(a mod 4), {n-2}. "
                  "Choose action a to reduce overlap. Observations count masks hitting 0 to 4 arcs. "
                  + ("Last result " + json.dumps(trials[-1]) if turn else "")
                  + " Allowed N: " + json.dumps(allowed))
        choice = json.loads(ask(prompt))
        if set(choice) != {"action"} or choice["action"] not in allowed:
            raise ValueError("invalid action")
        trials.append(evaluate(index, choice["action"]))
    return dict(index=index, n=n, t=t, trials=trials)


def verify_agent(index, report):
    try:
        actions = iter(r["action"] for r in report["trials"])
        replay = run_agent(index, lambda prompt: json.dumps(dict(action=next(actions))))
        return json.dumps(replay, sort_keys=True) == json.dumps(report, sort_keys=True)
    except (ValueError, TypeError, KeyError, StopIteration):
        return False
