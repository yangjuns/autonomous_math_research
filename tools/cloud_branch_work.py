"""Finite obstruction to two edge splits followed by width-seven resolution.

Fixing an edge to b removes it and flips the parity targets at both ends
when b = 1. After two such substitutions the sum of targets stays odd.
On the remaining connected graph the cut invariant in cloud_work applies,
now starting with clauses of widths one through three. Its closure is
independent of the targets, so one check covers all four assignments.
For the all-even control, take the XOR of a cycle through each selected
one-edge that avoids the other fixed edge.

A witness must survive *every* pair. Failure or truncation on even one
pair disqualifies the sample, without claiming a refutation exists.
This test gives no general algorithmic lower bound.
"""

import hashlib
from itertools import combinations
import json
import multiprocessing
import resource
import signal
import time

if __package__:
    from . import cloud_work as base
else:
    # The VM runs python3 -I in a private directory containing both scripts.
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cloud_work as base

WIDTH = 7
WORKERS = 30
ORDERS = (24, 26, 28)
SAMPLES = 512
MAX_LABELS = 8192


def closure(n, edges, width):
    """Bitmaps index prior labels by boundary size and incident edges."""
    cuts = [0] * n
    for i, (u, v) in enumerate(edges):
        cuts[u] |= 1 << i
        cuts[v] |= 1 << i
    queue = [(1 << v, cut) for v, cut in enumerate(cuts)]
    seen = {s for s, _ in queue}
    full = (1 << n) - 1
    sizes = [0] * (width + 1)
    incidence = [0] * len(edges)
    for index, (s, a) in enumerate(queue):
        size = a.bit_count()
        # ge[k] marks prior cuts sharing at least k edges with a.
        ge = [0] * (size + 1)
        remaining = a
        for count in range(1, size + 1):
            low = remaining & -remaining
            remaining ^= low
            i = low.bit_length() - 1
            hits = incidence[i]
            for k in range(count, 1, -1):
                ge[k] |= ge[k - 1] & hits
            ge[1] |= hits
            incidence[i] |= 1 << index
        matches = 0
        for other in range(1, width + 1):
            # Shared pivot, and |a union b| <= width + 1.
            matches |= sizes[other] & ge[max(1, size + other - width - 1)]
        sizes[size] |= 1 << index
        while matches:
            low = matches & -matches
            matches ^= low
            t, b = queue[low.bit_length() - 1]
            joined = s ^ t
            if joined == full:
                return "full"
            if joined not in seen:
                if len(seen) >= MAX_LABELS:
                    return "limit"
                seen.add(joined)
                queue.append((joined, a ^ b))
    return seen


def controls(n, edges, pair):
    """Build both fundamental cycles using paths in the remaining graph."""
    graph = [[] for _ in range(n)]
    for i, (u, v) in enumerate(edges):
        if i not in pair:
            graph[u].append((v, i))
            graph[v].append((u, i))
    paths = {0: 0}
    queue = [0]
    for u in queue:
        for v, i in graph[u]:
            if v not in paths:
                paths[v] = paths[u] | (1 << i)
                queue.append(v)
    if len(paths) == n:
        a, b = (paths[edges[i][0]] ^ paths[edges[i][1]] ^ (1 << i) for i in pair)
        return (0, a, b, a ^ b)


def certificate(pair, labels, models):
    return json.dumps([pair, len(labels), base.stamp(labels), models]).encode()


def investigate(edges):
    n = len(edges) * 2 // 3
    digest = hashlib.sha256()
    count = 0
    for pair in combinations(range(len(edges)), 2):
        models = controls(n, edges, pair)
        if models is None:
            return "disconnected"
        rest = [e for i, e in enumerate(edges) if i not in pair]
        labels = closure(n, rest, WIDTH)
        if isinstance(labels, str):
            return labels
        digest.update(certificate(pair, labels, models))
        count += 1
    return {
        "status": "found",
        "width": WIDTH,
        "n": n,
        "edges": [list(e) for e in edges],
        "pairs": count,
        "digest": digest.hexdigest(),
    }


def check_labels(n, edges, width):
    """Independent DFS. Recompute cuts, count overlaps by binary addition.

    A bitmap bit identifies a previously processed vertex set. As in the
    original set checker, compute boundaries directly from the graph.
    The three counter bits suffice for widths up to seven. This avoids
    a quadratic Python loop for each of up to 861 checks on the host.
    """
    assert 3 <= width <= 7
    todo = [1 << v for v in range(n)]
    known = set(todo)
    groups = []
    by_edge = {e: 0 for e in edges}
    by_size = [0] * (width + 1)
    while todo:
        s = todo.pop()
        boundary = [e for e in edges if ((s >> e[0]) ^ (s >> e[1])) & 1]
        if not boundary or len(known) > MAX_LABELS:
            return None
        bit = 1 << len(groups)
        ones = twos = fours = 0
        for e in boundary:
            mask = by_edge[e]
            fours ^= twos & ones & mask
            twos ^= ones & mask
            ones ^= mask
            by_edge[e] |= bit
        ge = (0, ones | twos | fours, twos | fours, fours | (ones & twos),
              fours, fours & (ones | twos), fours & twos, fours & twos & ones)
        for size in range(1, width + 1):
            required = max(1, size + len(boundary) - width - 1)
            possible = by_size[size] & ge[required]
            while possible:
                index = possible.bit_length() - 1
                possible ^= 1 << index
                new = s ^ groups[index]
                if new not in known:
                    known.add(new)
                    todo.append(new)
        groups.append(s)
        by_size[len(boundary)] |= bit
    return known


def verify(result):
    """Independently reconstruct the closure and check all four controls."""
    if not isinstance(result, dict) or result.get("status") != "found":
        return False
    n, edges = result.get("n"), result.get("edges")
    if (
        type(n) is not int or n not in ORDERS
        or type(result.get("width")) is not int or result["width"] != WIDTH
        or not isinstance(edges, list) or len(edges) != n * 3 // 2
        or type(result.get("pairs")) is not int
        or result["pairs"] != len(edges) * (len(edges) - 1) // 2
        or type(result.get("digest")) is not str or len(result["digest"]) != 64
    ):
        return False
    incident = [0] * n
    for i, e in enumerate(edges):
        if (
            not isinstance(e, list) or len(e) != 2
            or any(type(v) is not int for v in e)
            or not 0 <= e[0] < e[1] < n
        ):
            return False
        for v in e:
            incident[v] |= 1 << i
    graph = set(map(tuple, edges))
    if len(graph) != len(edges) or any(row.bit_count() != 3 for row in incident):
        return False
    digest = hashlib.sha256()
    for i, j in combinations(range(len(edges)), 2):
        pair = i, j
        rest = graph - {tuple(edges[i]), tuple(edges[j])}
        reached = {0}
        for _ in range(n):
            reached.update(v for e in rest if reached.intersection(e) for v in e)
        if len(reached) != n:
            return False
        models = controls(n, edges, pair)
        if not models or len(models) != 4:
            return False
        for bits, model in enumerate(models):
            if (
                (model >> i) & 1 != bits & 1 or (model >> j) & 1 != bits >> 1
                or any((row & model).bit_count() % 2 for row in incident)
            ):
                return False
        labels = check_labels(n, rest, WIDTH)
        if not labels:
            return False
        digest.update(certificate(pair, labels, models))
    return result["digest"] == digest.hexdigest()


def search():
    counts = {"full": 0, "limit": 0, "disconnected": 0}
    with multiprocessing.get_context("fork").Pool(WORKERS) as pool:
        for n in ORDERS:
            graphs = base.samples(n, SAMPLES)
            for result in pool.imap_unordered(investigate, graphs, chunksize=1):
                if isinstance(result, dict):
                    return dict(result, checked=sum(counts.values()) + 1, skipped=counts)
                counts[result] += 1
    return {"status": "inconclusive", "checked": sum(counts.values()), "skipped": counts}


def main():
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
