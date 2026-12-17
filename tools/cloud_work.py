"""Offline search for a bounded-width binary resolution obstruction.

A variable is attached to each edge of a connected simple cubic graph. Each
vertex specifies even incident parity except vertex 0, which specifies odd.
Encode each constraint by its four width-three clauses. Summing the equations
modulo two counts each edge twice, hence a contradiction. All-even constraints
have the all-zero model.

Certificate invariant for non-tautological derived clauses C: there is a set S
of vertices whose boundary edges are among the variables of C, and the parity
equation obtained by summing S implies C. Start with singleton vertices. When
resolving on x, if x is outside one boundary, its label remains sufficient:
a falsifying assignment for the resolvent could set x to falsify that parent.
Otherwise both boundaries contain x and their union has at most width+1 edges.
Use the symmetric difference of the two labels. In fact, to falsify the
resolvent, the two parent equations would have to force opposite values of x,
so their sum is violated. The new boundary is the symmetric difference of the
old boundaries. Tautological clauses do not help, as any non-tautological
consequence of resolving with a tautology weakens the other parent.

The empty clause would need an inconsistent equation on an empty boundary.
In a connected graph this requires the entire vertex set. Failure to reach it
in the over-approximation below rules out the specified resolution width.
Reaching it gives no certificate. No claim of minimum order or unrestricted
algorithmic lower bound follows from these sampled finite graphs.
"""

import hashlib
import json
import multiprocessing
import random
import resource
import signal
import time

WIDTH = 7
ORDERS = (16, 18, 20, 22)
SAMPLES = 512
MAX_LABELS = 4096
WORKERS = 16


def profile(n, edges):
    """Isomorphism invariant. Skipping collisions is fine for a sample."""
    graph = [set() for _ in range(n)]
    for i, j in edges:
        graph[i].add(j)
        graph[j].add(i)
    rows = []
    for start in range(n):
        frontier = reached = {start}
        layers = []
        while frontier:
            layers.append(
                (len(frontier), sum(len(graph[v] & frontier) for v in frontier))
            )
            frontier = set().union(*(graph[v] for v in frontier)) - reached
            reached = reached | frontier
        rows.append(tuple(layers))
    return tuple(sorted(rows))


def samples(n, limit=SAMPLES):
    """Take a ring plus a matching. Avoid triangles caused by short chords."""
    rng = random.Random(3001 + n)
    ring = [(i, (i + 1) % n) for i in range(n)]
    seen = set()
    for _ in range(200 * limit):
        order = list(range(n))
        rng.shuffle(order)
        chords = list(zip(order[::2], order[1::2]))
        if any(abs(i - j) in (1, 2, n - 1, n - 2) for i, j in chords):
            continue
        edges = sorted((min(i, j), max(i, j)) for i, j in ring + chords)
        key = profile(n, edges)
        if key not in seen:
            seen.add(key)
            yield edges
            if len(seen) == limit:
                return


def closure(n, edges, width):
    cuts = [0] * n
    for i, (u, v) in enumerate(edges):
        cuts[u] |= 1 << i
        cuts[v] |= 1 << i
    queue = [(1 << v, cut) for v, cut in enumerate(cuts)]
    labels = {s for s, _ in queue}
    for index, (s, a) in enumerate(queue):
        for t, b in queue[:index]:
            if a & b and (a | b).bit_count() <= width + 1:
                joined = s ^ t
                if joined == (1 << n) - 1:
                    return None
                if joined not in labels:
                    if len(labels) == MAX_LABELS:
                        return None
                    labels.add(joined)
                    queue.append((joined, a ^ b))
    return labels


def stamp(labels):
    return hashlib.sha256(json.dumps(sorted(labels)).encode()).hexdigest()


def investigate(edges):
    n = len(edges) * 2 // 3
    labels = closure(n, edges, WIDTH)
    if labels is None:
        return None
    return {
        "status": "found",
        "width": WIDTH,
        "n": n,
        "edges": [list(e) for e in edges],
        "labels": len(labels),
        "digest": stamp(labels),
        "even_model": 0,
    }


def check_labels(n, edges, width):
    """Independent set implementation, recomputing cuts directly from edges."""
    pending = [frozenset([v]) for v in range(n)]
    seen = set(pending)
    previous = []
    while pending:
        group = pending.pop()
        cut = {e for e in edges if (e[0] in group) != (e[1] in group)}
        if not cut or len(seen) > MAX_LABELS:
            return None
        for other, boundary in previous:
            if not cut.isdisjoint(boundary) and len(cut | boundary) <= width + 1:
                new = group.symmetric_difference(other)
                if new not in seen:
                    if len(new) == n or len(seen) == MAX_LABELS:
                        return None
                    seen.add(new)
                    pending.append(new)
        previous.append((group, cut))
    return {sum(1 << v for v in group) for group in seen}


def verify(result):
    """Accept only a locally reconstructed witness, never a remote success flag."""
    if not isinstance(result, dict) or result.get("status") != "found":
        return False
    n, rows = result.get("n"), result.get("edges")
    if (
        type(n) is not int
        or n not in ORDERS
        or type(result.get("width")) is not int
        or result["width"] != WIDTH
        or type(result.get("labels")) is not int
    ):
        return False
    if not isinstance(rows, list) or len(rows) != n * 3 // 2:
        return False
    if any(
        not isinstance(e, list)
        or len(e) != 2
        or any(type(v) is not int for v in e)
        or not 0 <= e[0] < e[1] < n
        for e in rows
    ):
        return False
    edges = {tuple(e) for e in rows}
    if len(edges) != len(rows):
        return False
    model = result.get("even_model")
    if type(model) is not int or model != 0:
        return False
    reached = {0}
    for _ in range(n):
        reached.update(v for e in edges if reached.intersection(e) for v in e)
    if len(reached) != n:
        return False
    for v in range(n):
        incident = [i for i, edge in enumerate(rows) if v in edge]
        if len(incident) != 3 or sum((model >> i) & 1 for i in incident) % 2:
            return False
    labels = check_labels(n, edges, WIDTH)
    return bool(
        labels
        and result.get("labels") == len(labels)
        and result.get("digest") == stamp(labels)
    )


def search():
    count = 0
    with multiprocessing.get_context("fork").Pool(WORKERS) as pool:
        for n in ORDERS:
            for result in pool.imap_unordered(investigate, samples(n), chunksize=1):
                count += 1
                if result:
                    return dict(result, checked=count)
    return {"status": "inconclusive", "checked": count}


def main():
    # Apply the limit before forking. Sixteen workers plus parent fit in 16 GiB.
    limit = 640 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    def timeout(*_):
        raise TimeoutError

    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(24 * 60)
    started = time.monotonic()
    try:
        result = search()
    except (TimeoutError, MemoryError):
        result = {"status": "inconclusive", "reason": "resource limit"}
    finally:
        signal.alarm(0)
    result["seconds"] = round(time.monotonic() - started, 3)
    print("LAB_RESULT=" + json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
