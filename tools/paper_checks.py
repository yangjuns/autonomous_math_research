"""Small independent controls for published notes and two unpublished extensions."""
from itertools import combinations, product
from random import Random

from tools import cyclic_matching, dense_partition


def matching():
    counts, _ = cyclic_matching.small(4)
    assert counts == {1: 24, 0: 24, 3: 8}
    blocks = [1, 2, 3, 5, 10, 21]
    for t in blocks:
        cyclic_matching.cycle(t)
    return {"blocks": blocks, "normalized_tables": sum(counts.values()), "no_perfect": counts[0]}


def partition():
    return [dense_partition.check(k) for k in range(7)]


def encoding():
    rng = Random(12)
    checks = 0
    for n in range(1, 7):
        for _ in range(100):
            clauses = [[(j, rng.randrange(2)) for j in rng.sample(range(n), rng.randint(1, n))]
                       for _ in range(rng.randint(1, 7))]
            for y in product(range(2), repeat=n):
                if not all(any(y[j] == b for j, b in c) for c in clauses):
                    continue
                for mask in range(1 << n):
                    original = {j for j in range(n) if mask >> j & 1}
                    live, bits, record = original.copy(), list(y), []
                    for c in clauses:
                        if any(y[j] == b and j not in live for j, b in c):
                            continue
                        step = []
                        for i, (j, b) in enumerate(c):
                            if j in live:
                                step.append((i, y[j]))
                                bits[j] = 1 - b
                                live.remove(j)
                        assert step
                        record.append(step)
                    for step in record:
                        c = next(c for c in clauses if not any(bits[j] == b for j, b in c))
                        for i, val in step:
                            j = c[i][0]
                            bits[j] = val
                            live.add(j)
                    assert tuple(bits) == y and live == original
                    checks += 1
    assert checks == 280496
    return checks


def restrictions():
    checks = 0
    for k in range(1, 6):
        for r in range(4):
            R = 2**k
            w = [(2*j+1)*2**i for j in range(2*r+2) for i in range(k)]
            S = sum(w)
            T = 5*S+6
            big = [2*S+3, 3*S+4, 4*S+5]
            assert S == (R-1)*(2*r+2)**2
            assert len(set(w+big)) == len(w)+3 and 0 < min(w) < max(big) < T
            assert S+sum(big) == 2*T and S+big[-1] == T-1 and sum(big[:2]) == T+1
            for removed in combinations(range(len(w)), r):
                for d in range(1, R+1):
                    seen = {0}
                    for i,a in enumerate(w):
                        if i not in removed:
                            seen |= {(x+a)%d for x in seen}
                        if len(seen) == d:
                            break
                    assert len(seen) == d
                    checks += 1
    return checks


if __name__ == "__main__":
    print(matching(), partition(), encoding(), restrictions())
