"""An exhaustive cross-check on bounded instances of the dense family."""

from itertools import combinations_with_replacement
from math import lcm


def instance(k: int) -> tuple[list[int], int]:
    if type(k) is not int or k < 0:
        raise ValueError("k must be a nonnegative integer")
    r = 6 << k
    return [r+1] + [6 << i for i in reversed(range(k))] + [4, 3, 2], r+2


def check(k: int) -> tuple[int, int, int]:
    weights, target = instance(k)
    assert len(weights) == len(set(weights)) == k+4
    assert 2 <= min(weights) <= max(weights) < target
    assert sum(weights) == 2*target
    sums = {0}
    for a in weights:
        sums |= {s+a for s in sums}
    assert set(range(2*target+1)) - sums == {1, target, 2*target-1}
    deviations = {abs(s-target) for s in sums}
    assert deviations == set(range(1, target-1)) | {target}
    passes = {d for d in range(1, 2*target+1) if any(x % d == 0 for x in deviations)}
    assert passes == deviations
    for ds in combinations_with_replacement(range(2, 17), 3):
        direct = any(all(s % d == target % d for d in ds) for s in sums)
        assert direct == (lcm(*ds) in deviations)
    return k+4, target, min(set(range(1, 2*target+1))-passes)


if __name__ == "__main__":
    for k in range(9):
        print(*check(k))
