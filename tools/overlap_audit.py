"""Verify finite cyclic mask counts by multiplying one factor per position."""
from collections import Counter
from math import comb


def histogram(n, t, offsets):
    # The exponent of each arc variable only matters up to two.
    states = Counter({(0, (0, 0, 0, 0)): 1})
    for i in range(n):
        inside = tuple((i - a) % n < 4 for a in offsets)
        nxt = states.copy()
        for (weight, counts), multiplicity in states.items():
            if weight < t:
                hits = tuple(min(2, v + inc) for v, inc in zip(counts, inside))
                nxt[weight + 1, hits] += multiplicity
        states = nxt
    bins = [0] * 5
    for (weight, counts), multiplicity in states.items():
        if weight == t:
            bins[counts.count(2)] += multiplicity
    single = sum(comb(4, k) * comb(n - 4, t - k) for k in range(2, min(4, t) + 1))
    if sum(bins) != comb(n, t) or sum(i * count for i, count in enumerate(bins)) != 4 * single:
        raise ValueError("mask mass or single-arc count mismatch")
    return bins


def check(result):
    rows = result["reports"]
    if result.get("status") != "found" or len(rows) != 20:
        raise ValueError("incomplete batch")
    improved = tied = 0
    for i, row in enumerate(rows):
        n, t = 12 + i // 4, 2 + i % 4
        if (row["index"], row["n"], row["t"]) != (i, n, t):
            raise ValueError("wrong group")
        trials = row["trials"]
        if len(trials) != 2 or trials[0]["action"] == trials[1]["action"]:
            raise ValueError("expected two distinct layouts")
        for trial in trials:
            a = trial["action"]
            if type(a) is not int or not 0 <= a < 12:
                raise ValueError("invalid layout")
            offsets = [0, 1 + a // 4, (n // 2) - 1 + a % 4, n - 2]
            bins = histogram(n, t, offsets)
            if (trial["offsets"] != offsets or trial["observations"] != bins
                    or trial["covered"] != sum(bins[1:])):
                raise ValueError(f"incorrect result in group {i}")
        x, y = (trial["covered"] for trial in trials)
        improved += y > x
        tied += y == x
    return dict(groups=len(rows), layouts=2 * len(rows), improved=improved, tied=tied,
                decreased=len(rows) - improved - tied)
