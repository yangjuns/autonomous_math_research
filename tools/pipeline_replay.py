"""Small deterministic replays for the public criteria, without generated programs."""
from tools import parallel_witnesses, projection_error


def check():
    cubes = [[x for x in range(16) if not (x >> i) & 1] for i in range(4)]
    pairs = [[1, 0], [1, 3], [1, 5], [1, 9]]
    bad = [[0, 1], [0, 2], [0, 4], [0, 8, 16, 24], [0, 1, 2, 3, 8, 9, 10, 11],
           [0, 1, 4, 5, 16, 17, 20, 21]]
    checks = [projection_error.check(i, w) for i, w in enumerate(
        (cubes, pairs, bad, [55, 109, 185, 238]))]
    if checks != [True, True, False, False]:
        raise AssertionError(checks)
    items = [1, 16, 20, 29, 36, 40]
    sums = {sum(v for i, v in enumerate(items) if (mask >> i) & 1) for mask in range(64)}
    hits = {m: sorted(s for s in sums if (s - 71) % m == 0) for m in (15, 21, 35, 105)}
    if (not parallel_witnesses.check(2, items) or hits[105]
            or any(not hits[m] for m in (15, 21, 35))):
        raise AssertionError(hits)
    # Two copies of K4 minus one edge, sharing a missing-edge endpoint.
    spindle = [[0,1],[0,2],[1,2],[1,3],[2,3],[0,4],[0,5],[4,5],[4,6],[5,6],[3,6]]
    if not parallel_witnesses.check(4, spindle):
        raise AssertionError("incorrect graph witness")
    return dict(projection=checks, subset=hits, coloring=spindle)


if __name__ == "__main__":
    print(check())
