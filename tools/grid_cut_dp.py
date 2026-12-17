"""Independent exact minimum cuts on the split torus by a row transfer."""


def minima(q):
    masks = range(1 << q)
    full = (1 << q) - 1

    def rot(x, s):
        return ((x << s) | (x >> (q - s))) & full

    weight = int.bit_count
    # For each pattern of vertical vertices on a row, optimize its horizontal
    # pattern for each possible number of included vertices on the row.
    inside = {}
    for v in masks:
        costs = {}
        for h in masks:
            count = weight(h) + weight(v)
            cost = weight(h ^ rot(h, 1)) + weight(h ^ v)
            costs[count] = min(cost, costs.get(count, 1000))
        inside[v] = costs
    minima = {}
    for start in masks:
        if start > min(rot(start, i) for i in range(q)):
            continue
        states = {(start, k): cost for k, cost in inside[start].items()}
        for _ in range(1, q):
            following = {}
            for (prev, size), cost in states.items():
                for cur in masks:
                    lower = cost + weight(cur ^ prev)
                    for count, add in inside[cur].items():
                        if size + count <= q * q:
                            key = cur, size + count
                            following[key] = min(lower + add, following.get(key, 1000))
            states = following
        for (end, size), cost in states.items():
            minima[size] = min(minima.get(size, 1000), cost + weight(end ^ start))
    return dict(sorted(minima.items()))


if __name__ == "__main__":
    cuts = minima(5)
    print(cuts)
    assert min(c for s, c in cuts.items() if s > 0) == 3
    assert min(c for s, c in cuts.items() if s >= 17) == 10
