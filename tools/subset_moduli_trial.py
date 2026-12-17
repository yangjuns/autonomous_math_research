"""Offline certificates for subset sum with independent groups of moduli."""

import json
from math import lcm


def instance(k):
    if type(k) is not int or k < 1:
        raise ValueError("expected a positive integer")
    r = 1 << k
    return [1 << i for i in range(k)] + [j * r + 1 for j in (2, 3, 4)], 5 * r + 1


def witness(k, moduli):
    """One common subset for a group whose LCM is in the guaranteed interval."""
    weights, target = instance(k)
    moduli = tuple(moduli)
    if not moduli or any(type(m) is not int or m < 2 for m in moduli):
        raise ValueError("expected moduli >= 2")
    d = lcm(*moduli)
    if d > 3 << k:
        raise ValueError("outside the guaranteed interval")
    j, bits = divmod(target - d - 1, 1 << k)
    return [weights[k + j - 2]] + [x for x in weights[:k] if x & bits]


def certificate(k):
    """Bound joint check sizes for moduli in [2, k²] using integer arithmetic."""
    weights, target = instance(k)
    if k < 8:
        raise ValueError("group bounds require k >= 8")
    maximum = k * k
    limit = 3 << k
    if sum(weights) != 2 * target or sum(weights[:-3]) + weights[-1] != target - 1:
        raise AssertionError("invalid gap")
    size, product = 0, 1
    while product * maximum <= limit:
        product *= maximum
        size += 1
    joint = 1
    for m in range(maximum, maximum - k, -1):
        joint = lcm(joint, m)
        if joint > target:
            break
    if joint <= target:
        raise AssertionError("expected a rejecting group")
    return {
        "k": k,
        "target": target,
        "independent_through": limit,
        "first_failure": limit + 1,
        "pool_max": maximum,
        "all_groups_through_size": size,
        "rejecting_group": [m, maximum],
        "rejecting_lcm": joint,
    }


def experiment():
    return [certificate(k) for k in (8, 32, 128, 512)]


if __name__ == "__main__":
    print(json.dumps(experiment(), indent=2))
