"""Bounded finite games for the sparse hitting study. Standard library only.

The input player reveals columns up to d places ahead. A selection must leave g
unselected columns before the next one. Every row occurring k times must be hit.
Each task compares two recurrences. A losing game refutes a universal strategy
at these parameters, not the unbounded recurrence theorem.
"""
import base64
from functools import lru_cache
from hashlib import sha256
import json
from multiprocessing import get_context
from pathlib import Path
from queue import Empty
import sys
import time
import zlib

LIMIT = 1_500_000
SECONDS = 180
SEATS = 10
PREFIX = "SPARSE_GAME_V1 "


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def catalog():
    cases = []
    # Compare the last potentially losing threshold with and without preview.
    # Two smaller horizons check sensitivity to the finite endpoint.
    for m, g, n in ((4, 2, 15), (4, 1, 16), (3, 3, 15), (3, 2, 12),
                    (3, 1, 10), (4, 2, 10), (3, 2, 8), (4, 1, 9)):
        for d in range(3):
            k = (m-1)*g
            key = [n, m, g, k, d]
            cases.append(dict(id=sha256(encode(key)).hexdigest(), params=key,
                              label=f"{n}列{m}行·间隔{g}·阈值{k}·预读{d}"))
    return cases


class Cutoff(Exception):
    pass


def strategy(params, tick):
    """Input first. Sort exchangeable rows, retaining the pending bits of each."""
    n, m, g, k, d = params

    @lru_cache(maxsize=None)
    def win(left, ahead, gap, rows):
        tick()
        if not rows:
            return True
        if not left:
            return all(need > 0 for need, _ in rows)
        if ahead < min(d+1, left):
            for col in range(1 << len(rows)):
                new = tuple(sorted((need, bits | (((col >> i) & 1) << ahead))
                                   for i, (need, bits) in enumerate(rows)))
                if not win(left, ahead+1, gap, new):
                    return False
            return True
        for take in (False, True):
            if take and (gap or not any(bits & 1 for _, bits in rows)):
                continue
            tail = []
            for need, bits in rows:
                if take and bits & 1:
                    continue
                delta = max(0, need - (bits & 1))
                if delta <= left - ahead + (bits >> 1).bit_count():
                    tail.append((delta, bits >> 1))
            if win(left-1, ahead-1, g if take else max(0, gap-1), tuple(sorted(tail))):
                return True
        return False

    try:
        return win(n, 0, 0, ((k, 0),)*m)
    finally:
        win.cache_clear()


def adversary(params, tick):
    """Column masks with fixed row identities. True means the input player wins."""
    n, m, g, k, d = params

    @lru_cache(maxsize=None)
    def force(at, free, counts, preview):
        tick()
        if at == n:
            return any(v == k for v in counts)
        if all(v == -1 or v + n - at < k for v in counts):
            return False
        if len(preview) < min(n-at, d+1):
            # Bits in covered rows never affect later obligations.
            mask = sum(1 << i for i, v in enumerate(counts) if v >= 0)
            col = mask
            while True:
                if force(at, free, counts, preview + (col,)):
                    return True
                if col == 0:
                    return False
                col = (col - 1) & mask
        first = preview[0]
        if at >= free:
            take = tuple(-1 if first & (1 << i) else v for i, v in enumerate(counts))
            if not force(at+1, at+g+1, take, tuple(c & ~first for c in preview[1:])):
                return False
        skipped = tuple(min(k, v+int(bool(first & (1 << i)))) if v != -1 else -1
                        for i, v in enumerate(counts))
        return force(at+1, max(at+1, free), skipped, preview[1:])

    try:
        return force(0, 0, (0,)*m, ())
    finally:
        force.cache_clear()


def solve(params, progress, until):
    count = 0
    last = time.monotonic()

    def tick():
        nonlocal count, last
        count += 1
        if count > LIMIT:
            raise Cutoff("states")
        if count == 1 or count % 4096 == 0:
            if time.time() >= until:
                raise Cutoff("deadline")
            now = time.monotonic()
            if count == 1 or now-last >= 1:
                progress(count)
                last = now

    answer, rival, split, reason = None, None, 0, None
    try:
        answer = strategy(params, tick)
        split = count
        rival = adversary(params, tick)
        if answer == rival:
            reason = "mismatch"
    except Cutoff as exc:
        reason = str(exc)
    state = "failed" if reason else "exhausted" if answer else "witness"
    return dict(state=state, steps=count, split=split, strategy=answer, adversary=rival, reason=reason)


def seat(worker, tasks, messages, expiry):
    for task in iter(tasks.get, None):
        start = time.time()
        if start >= expiry - 60:
            return
        def send(steps):
            messages.put(("active", dict(id=task["id"], seat=worker, start=start, progress=time.time(), steps=steps)))
        data = solve(task["params"], send, min(start+SECONDS, expiry-45))
        messages.put(("ended", dict(id=task["id"], seat=worker, start=start, end=time.time(), **data)))


def envelope(data):
    payload = encode(data)
    return PREFIX + sha256(payload).hexdigest() + " " + base64.b64encode(zlib.compress(payload, 9)).decode()


def main():
    cfg = json.loads(Path(sys.argv[1]).read_text())
    work = catalog()
    root = Path.cwd()
    if work != cfg["tasks"] or cfg["seats"] != SEATS or cfg["source"] != sha256(Path(__file__).read_bytes()).hexdigest():
        raise ValueError("wrong study")
    if time.time() >= cfg["expires"]-60:
        return
    guard = root / "started"
    if guard.exists():
        # Never repeat a job after a reboot or interruption.
        if (root / "finished").is_file():
            print((root / "finished").read_text(), flush=True)
        return
    guard.touch(exist_ok=False)
    ctx = get_context("fork")
    tasks, messages = ctx.SimpleQueue(), ctx.Queue()
    processes = [ctx.Process(target=seat, args=(i, tasks, messages, cfg["expires"])) for i in range(SEATS)]
    for proc in processes:
        proc.start()
    for job in work:
        tasks.put(job)
    for _ in processes:
        tasks.put(None)
    active, ended = {}, []
    last = 0.0
    full = False
    while time.time() < cfg["expires"]-10:
        try:
            event, data = messages.get(timeout=0.3)
            if event == "active":
                active[data["seat"]] = data
            else:
                active.pop(data["seat"], None)
                ended.append(data)
        except Empty:
            if not any(p.is_alive() for p in processes) and len(ended) < len(work):
                raise RuntimeError("unfinished jobs")
        now = time.time()
        done = len(ended) == len(work)
        if now-last >= 3 or done or (not full and len(active) == SEATS):
            full |= len(active) == SEATS
            rows = ended + list(active.values())
            peak = max((sum(x["start"] <= r["start"] < x.get("end", now+1) for x in rows)
                        for r in rows), default=0)
            report = dict(at=now, run=cfg["run"], active=list(active.values()), ended=ended,
                          peak=peak, replenished=len(rows)-len({x["seat"] for x in rows}), drained=done)
            frame = envelope(report)
            if done:
                (root / "finished.tmp").write_text(frame)
                (root / "finished.tmp").replace(root / "finished")
            print(frame, flush=True)
            last = now
        if done:
            # Preserve the original timestamps. The serial line is shared with
            # two independent publishers, and a frame may be interleaved.
            for delay in (0.7, 1.3):
                time.sleep(delay)
                print(frame, flush=True)
            break
    for proc in processes:
        proc.join(timeout=2)
        if proc.is_alive():
            proc.terminate()


if __name__ == "__main__":
    main()
