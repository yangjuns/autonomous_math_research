"""Independent finite checks of one recorded instance per VM topic, no model calls."""
from itertools import combinations
from random import Random

from tools.branch_checks import colorable, graph, trace_counts


def partition():
    rng = Random(851003)
    weights = rng.sample(range(1, 62 * 13), 13)
    weights[-1] += sum(weights) % 2
    target = sum(weights) // 2
    gaps = {abs(sum(s)-target) for i in range(14) for s in combinations(weights, i)}
    if 0 in gaps or any(all(d % m for d in gaps) for m in range(2, 607)) or any(d % 607 == 0 for d in gaps):
        raise AssertionError("modulus mismatch")
    return weights


def matching():
    rng = Random(710000)
    symbols = list(range(6))*3
    for _ in range(10000):
        rng.shuffle(symbols)
        edges = [(i//3, (i//3 + i%3)%6, s) for i,s in enumerate(symbols)]
        if all(sum(a == b for a,b in zip(x,y)) < 2 for x,y in combinations(edges,2)):
            break
    else:
        raise AssertionError("no simple matching instance")
    def possible(k):
        return any(all(len(set(col)) == k for col in zip(*m)) for m in combinations(edges,k))
    if possible(6) or not possible(5):
        raise AssertionError("matching mismatch")
    return 5


def switch():
    rng = Random(720900)
    common = [list(e) for e in combinations(range(4,12),2) if rng.random() < .15+.06*9]
    common.extend([[0,1],[1,2],[2,3],[0,3]])
    pairs = [rng.sample(range(4),2) for _ in range(8)]
    def build(flip):
        return graph(12, common+[[u,v] for v,row in enumerate(pairs,4)
                                 for u in range(4) if (u in row) != flip])
    def omega(adj):
        return next(k for k in range(12,0,-1) if any(
            all(v in adj[u] for u,v in combinations(s,2)) for s in combinations(range(12),k)))
    a,b = build(False),build(True)
    if list(trace_counts(a)) != list(trace_counts(b)) or (omega(a),omega(b)) != (6,5):
        raise AssertionError("switch mismatch")
    return [6,5]


def coloring():
    edges = list(combinations(range(20),2))
    Random(881100).shuffle(edges)
    accepted = set()
    for u,v in edges:
        if not any((u,w) in accepted and (w,v) in accepted for w in range(20)):
            accepted.update([(u,v),(v,u)])
    adj = graph(20, [[u,v] for u,v in accepted if u<v])
    if len(accepted) != 140 or colorable(adj,set(range(20))):
        raise AssertionError("coloring mismatch")
    return 70


def check():
    # Each parity leaf is an affine subspace. An odd positive count forces
    # a singleton positive leaf, requiring five tests. Reading all bits suffices.
    bits = sum(1<<x for x in Random(790700).sample(range(32), 9))
    if bits != 584146945 or bits.bit_count()%2 == 0:
        raise AssertionError("parity mismatch")
    return dict(weights=partition(), matching=matching(), clique=switch(), edges=coloring(), depth=5)


if __name__ == "__main__":
    print(check())
