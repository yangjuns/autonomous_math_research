"""Synthetic WAL lease overlap, not a measure of compute capacity or research speed.

Run with python3 -B -m tools.check_lease_capacity. Uses temporary databases only.
"""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Barrier
from time import perf_counter

if __package__:
    from .lease_queue import Queue
else:
    from lease_queue import Queue


def _check(condition, message):
    if not condition:
        raise AssertionError(message)


def _candidate(ident):
    return dict(id=ident, state="candidate", marker="synthetic-" + ident)


def _peak(intervals):
    events = [(start, 1) for _, start, _ in intervals] + [(end, -1) for _, _, end in intervals]
    held = peak = 0
    for _, change in sorted(events):
        held += change
        peak = max(peak, held)
    return peak


def trial(search, tasks=144, producers=0):
    """Each wave hands one quarter of its IDs to the next wave's reviewers."""
    if search <= 0 or search % 4 or tasks % search or tasks < 2 * search:
        raise ValueError("use complete waves, at least two, with four searches per reviewer")
    if producers and (producers * 4 != search or tasks < 3 * search):
        raise ValueError("each producer supplies four new IDs per wave, for at least three waves")
    review = search // 4
    waves = tasks // search
    ids = [str(i) for i in range(tasks)]
    candidates = set(ids[::4])
    workers = search + review + producers
    barrier = Barrier(workers, timeout=20)
    rounds = range(-1 if producers else 0, waves + 1)

    def produce(queue, index):
        offered = admitted = 0
        try:
            permit = queue.acquire("propose", index, perf_counter(), 60)
            _check(permit is not None, "producer already claimed")
            for wave in rounds:
                barrier.wait()
                barrier.wait()  # Search and review consumers have acquired their leases.
                if wave + 1 < waves:
                    base = (wave + 1) * search
                    offset = base + 4 * index
                    batch = ids[offset:offset + 4]
                    # Race the next producer for one ID, and replay one currently leased ID.
                    batch.append(ids[base + 4 * ((index + 1) % producers)])
                    if wave >= 0:
                        batch.append(ids[offset - search])
                    added = queue.publish(batch, tasks, producer=permit, now=perf_counter())
                    _check(3 <= added <= 5, "producer admission outside its overlapping range")
                    offered += len(batch)
                    admitted += added
                barrier.wait()
            _check(queue.release(permit), "producer release failed")
            return offered, admitted
        except BaseException:
            barrier.abort()
            raise

    def consume(queue, kind, seat):
        results = []
        try:
            for wave in rounds:
                working = 0 <= wave < waves if kind == "search" else wave > 0
                barrier.wait()  # All finishes from the previous wave have committed.
                if working:
                    claim = queue.claim(kind, seat, perf_counter(), 60)
                    start = perf_counter()
                    _check(claim and claim["attempts"] == 1, "missing or retried claim")
                    ident = claim["id"]
                    if kind == "review":
                        _check(claim["row"] == _candidate(ident), "candidate changed in transit")
                        row = dict(claim["row"], state="verified")
                    else:
                        _check(claim["row"] is None, "unexpected prior search row")
                        row = _candidate(ident) if ident in candidates else dict(id=ident, state="exhausted")
                barrier.wait()  # Hold every successful lease until the other claims return.
                if producers:
                    barrier.wait()  # Keep both kinds leased throughout the competing publishes.
                if working:
                    end = perf_counter()
                    _check(queue.finish(claim["token"], row, end), "completion refused")
                    results.append((ident, start, end))
            return results
        except BaseException:
            barrier.abort()
            raise

    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "queue.sqlite"
        start = perf_counter()
        controller = Queue(path, "synthetic")
        if not producers:
            _check(controller.publish(ids, tasks) == tasks, "incomplete publish")
        with ThreadPoolExecutor(max_workers=workers) as pool:
            writers = [pool.submit(produce, Queue(path, "synthetic"), index)
                       for index in range(producers)]
            futures = [(kind, pool.submit(consume, Queue(path, "synthetic"), kind, seat))
                       for kind, seats in (("search", search), ("review", review))
                       for seat in range(seats)]
            history = {"search": [], "review": []}
            totals = [future.result() for future in writers]
            for kind, future in futures:
                history[kind].extend(future.result())
        snapshot = controller.snapshot()
        offered = sum(pair[0] for pair in totals) if producers else tasks
        admitted = sum(pair[1] for pair in totals) if producers else tasks
        published = snapshot["published"]
        _check(admitted == len(published) == tasks and set(published) == set(ids),
               "duplicate or missing admission")
        if producers:
            _check(offered > admitted and snapshot["batches"] == waves * producers,
                   "not every producer published overlapping IDs")
        else:
            _check(published == ids, "FIFO publication order changed")
        peaks = {kind: _peak(items) for kind, items in history.items()}
        for kind, expected in (("search", set(ids)), ("review", candidates)):
            actual = [ident for ident, _, _ in history[kind]]
            _check(len(actual) == len(expected) and set(actual) == expected, f"{kind} lost or repeated IDs")
        _check(peaks == dict(search=search, review=review), "held lease peak below target")
        _check(_peak(history["search"] + history["review"]) == search + review,
               "search and review peaks did not overlap")
        expected = [dict(_candidate(i), state="verified") if i in candidates
                    else dict(id=i, state="exhausted") for i in published]
        _check(snapshot["ended"] == expected, "receipt mismatch")
        _check(not any(snapshot[k] for k in ("busy", "ready", "active", "reviewing", "dead", "retries")),
               "unfinished or recovered tasks")
        return dict(tasks=tasks, reviews=len(candidates), held_peak=peaks, producers=producers,
                    offered=offered, admitted=admitted, batches=snapshot["batches"],
                    seconds=round(perf_counter() - start, 6))


if __name__ == "__main__":
    for count, tasks, producers in ((12, 144, 0), (24, 144, 0), (48, 144, 0), (120, 360, 30)):
        runs = [trial(count, tasks, producers) for _ in range(3)]
        times = [run["seconds"] for run in runs]
        print(json.dumps(dict(runs[0], search=count, review=count // 4,
                              seconds=times, median_seconds=median(times))), flush=True)
