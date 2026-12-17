"""Independent finite checks for the cyclic extension of the cubic table."""
from collections import Counter
from itertools import combinations, permutations, product

BASE = "011 022 033 102 123 130 203 210 231 301 312 320".split()
SIGNS = (1,1,-1,-1,0,2,2,-1,0,0,1,0)
THREE = (0,3,11)

def is_matching(edges):
    return all(len({e[p] for e in edges}) == len(edges) for p in range(3))


def small(n):
    # For n=4, relabel columns and symbols by the row in which they are absent.
    cells = [tuple(c for c in range(n) if n == 3 or c != r) for r in range(n)]
    counts = Counter()
    bad = []
    for values in product(*(permutations(row) for row in cells)):
        edges = [(r,c,s) for r in range(n) for c,s in zip(cells[r], values[r])]
        if len(set((c,s) for _,c,s in edges)) != len(edges):
            continue
        count = sum(is_matching(selected) for selected in combinations(edges,n))
        counts[count] += 1
        if not count:
            bad.append(edges)
    return counts, bad


def cycle(t):
    assert t > 0
    edges = [tuple(4*((i + int(p == 2 and e == "301")) % t) + int(x)
                   for p,x in enumerate(e)) for i in range(t) for e in BASE]
    for p,q in combinations(range(3),2):
        assert len(set((e[p],e[q]) for e in edges)) == len(edges)
    for p in range(3):
        assert Counter(e[p] for e in edges) == Counter({v:3 for v in range(4*t)})
        sums = Counter()
        for e,w in zip(edges,SIGNS*t,strict=True):
            sums[e[p]] += w
        assert sums == Counter({v:1 for v in range(4*t)})
    active = {(0,0)}
    last = 0
    while len(active) > last:
        last = len(active)
        for e in edges:
            if active.intersection(enumerate(e)):
                active.update(enumerate(e))
    assert len(active) == 12*t
    assert is_matching([edges[12*i+j] for i in range(t) for j in THREE])
    for i in range(t):
        assert not any(is_matching(c) for c in combinations(edges[12*i:12*i+12],4))


if __name__ == "__main__":
    for n in [3,4]:
        counts,bad = small(n)
        assert counts == ({3:12} if n == 3 else {1:24, 0:24, 3:8})
        print(n, counts)
    for t in [1,2,3,5,10,21]:
        cycle(t)
        print(t, "blocks verified")
