"""Replay archived cut closures and find minimal sets of fixed variables."""
from itertools import combinations
import json
from pathlib import Path
from time import perf_counter

from tools import cloud_branch_work as work


def read_trial(prefix):
    directory = Path(__file__).resolve().parents[1] / ".lab" / "cloud-trial"
    path, = directory.glob(prefix + "*/result.json")
    return json.loads(path.read_text())


def replay():
    start = perf_counter()
    first = read_trial("c0ed9e708b3e449a")
    second = read_trial("acfa9fdf386e5983")
    if not work.base.verify(first):
        raise ValueError("unverified width-seven archive")
    if (second["status"] != "inconclusive" or second["checked"] != 1536 or
            second["skipped"] != {"full": 1524, "limit": 12, "disconnected": 0}):
        raise ValueError("unexpected branch archive")
    n, graph = first["n"], list(map(tuple, first["edges"]))
    if len(graph) != 33 or first["width"] != 7:
        raise ValueError("wrong graph")
    hard = {(): first["labels"]}
    minimal = []
    tested = 0
    # A restriction of a refutation does not increase width. A minimal
    # successful split must therefore have all immediate subsets hard.
    for k in range(1, 4):
        for fixed in combinations(range(len(graph)), k):
            if not all(s in hard for s in combinations(fixed, k - 1)):
                continue
            tested += 1
            edges = [e for i, e in enumerate(graph) if i not in fixed]
            reached = {0}
            for _ in range(n):
                reached.update(v for e in edges if reached.intersection(e) for v in e)
            if len(reached) != n:
                raise ValueError("disconnected restriction")
            labels = work.closure(n, edges, 7)
            if labels == "full":
                minimal.append(fixed)
            elif isinstance(labels, set) and labels == work.check_labels(n, edges, 7):
                hard[fixed] = len(labels)
            else:
                raise ValueError(("incomplete or inconsistent", fixed))
    if any(len(s) >= 3 for s in hard):
        raise ValueError("extend the search before claiming completeness")
    return dict(vm2=second, tested=tested, hard=list(hard.items()),
                minimal=minimal, seconds=round(perf_counter() - start, 4))


if __name__ == "__main__":
    print(json.dumps(replay()))
