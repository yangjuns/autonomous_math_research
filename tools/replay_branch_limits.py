"""Reproduce the 15 December two-edge sample and retry truncated cases offline.

Run python3 -m tools.replay_branch_limits. No cloud credentials are needed.
The output only describes the filter. A 'full' closure does not establish
that a refutation exists. The sample indices start at zero within each order.
"""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json

from tools import cloud_branch_work as work


def examine(args):
    n, index, graph = args
    first = work.investigate(graph)
    if first != "limit":
        return n, index, first, None
    original = work.MAX_LABELS
    try:
        work.MAX_LABELS = original * 4
        return n, index, first, work.investigate(graph)
    finally:
        work.MAX_LABELS = original


def replay():
    cases = (
        (n, index, graph)
        for n in work.ORDERS
        for index, graph in enumerate(work.base.samples(n, work.SAMPLES))
    )
    with ProcessPoolExecutor(5) as pool:
        rows = list(pool.map(examine, cases, chunksize=5))
    if any(isinstance(row[2], dict) or isinstance(row[3], dict) for row in rows):
        raise ValueError("unexpected candidate, recheck sample and implementation")
    counts = Counter(row[2] for row in rows)
    if counts != {"full": 1524, "limit": 12}:
        raise ValueError("sample did not reproduce the VM's counters")
    return {
        "original": counts,
        "retry_limit": work.MAX_LABELS * 4,
        "retried": [(n, i, retry) for n, i, first, retry in rows if first == "limit"],
    }


if __name__ == "__main__":
    print(json.dumps(replay(), indent=2))
