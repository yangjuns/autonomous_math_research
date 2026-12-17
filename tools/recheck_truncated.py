"""Replay the second cloud trial with a separate check for the truncated graphs."""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from time import perf_counter
from tools import cloud_branch_work as work


def classify(item):
    n, index, edges = item
    first = work.investigate(edges)
    if first != 'limit':
        return (n, index, first, first)
    old = work.MAX_LABELS
    try:
        work.MAX_LABELS = old * 4
        second = work.investigate(edges)
        if isinstance(second, dict) and not work.verify(second):
            raise ValueError("unverified candidate")
        return (n, index, first, second)
    finally:
        work.MAX_LABELS = old


def check(workers=4):
    start = perf_counter()
    inputs = ((n, i, graph) for n in work.ORDERS
              for i, graph in enumerate(work.base.samples(n, work.SAMPLES)))
    with ProcessPoolExecutor(workers) as pool:
        rows = list(pool.map(classify, inputs, chunksize=2))
    counts = Counter(r[2] if isinstance(r[2], str) else "candidate" for r in rows)
    if counts != {'full': 1524, 'limit': 12}:
        raise AssertionError(counts)
    return dict(original=counts, rechecked=[(n, i, s) for n, i, t, s in rows if t == 'limit'],
                workers=workers, seconds=round(perf_counter()-start, 3))


if __name__ == "__main__":
    print(check())
