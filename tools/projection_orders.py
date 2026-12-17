"""Finite checks of local gadgets and constants. Does not instantiate the infinite family."""

from itertools import combinations, product
from math import log


def constants():
    q, d, m = 4096, 2**25, 2**40
    assert m % (2 * q) == 0
    assert m // 2 - q * q // 2 - 4 * d - m // 8 >= m // 4
    assert 2 * log(2) + q / 128 * log(3 / 4) < 0
    assert log(4) - d / 65536 <= -510
    assert 2 * log(2) - 510 / 64 < 0
    assert 1 / 16 + 15 / 16 * 1 / 16 < 1 / 8


def local():
    # Two graphs per color, extra B label block and two distinct trigger blocks.
    # Encode exactly the active path and potential interference. Other positions
    # are dropped. This is a local fixture, not a small instance of the union bound.
    clauses = []

    def implies(a, b, c):
        clauses.append((-a, -b, c))

    def edge(s, x, y, t, a, b, c, e):
        for k in a, b:
            implies(k, x, y)
        implies(c, s, x)
        implies(e, y, t)

    # A target source/target 1,2, four ordinary vertices 3..6.
    # B ordinary labels 7..18; B triggers 19,20 and 21,22.
    for i in range(3):
        edge(1, 3 + i, 4 + i, 2, *range(7 + 4 * i, 11 + 4 * i))
    implies(19, 20, 1)
    implies(21, 22, 23)
    edge(23, 24, 25, 26, 7, 8, 9, 18)  # labels reused across A graphs
    # C can be triggered only by distinct A graphs.
    implies(3, 24, 27)
    edge(27, 28, 29, 30, 3, 4, 5, 6)
    # B would depend on C.
    implies(28, 31, 32)
    edge(32, 19, 20, 33, 28, 29, 34, 35)
    clauses.extend([(-t,) for t in (2, 26, 30, 33)])

    def holds(true):
        return all(any((abs(x) in true) == (x > 0) for x in row) for row in clauses)

    for v in [set(), {1}, *({x} for x in (*range(7, 23), 24, 25, 28, 29, 31, 34, 35))]:
        assert holds(v)
    pairs = ((7, 8), (11, 12), (15, 16))
    # Independent brute force extension, with extra deleted labels and other graph bit.
    deleted = (3, 4, 5, 6, 10, 21, 24)
    checked = rejected = 0
    for ds, dt in product((False, True), repeat=2):
        missing = deleted + ((1,) if ds else ()) + ((2,) if dt else ())
        additions = [
            set(c) for r in range(len(missing) + 1) for c in combinations(missing, r)
        ]

        def can_extend(bits, additions=additions):
            return any(holds(bits | a) for a in additions)

        fixed = {19, 20, 9, 18} | (set() if ds else {1})
        for choices in product(*[(None, p, q, (p, q)) for p, q in pairs]):
            bits = fixed.copy()
            for bit in choices:
                if bit:
                    bits.update(bit if isinstance(bit, tuple) else (bit,))
            ok = can_extend(bits)
            assert ok == (None in choices)
            checked += 1
            rejected += int(not ok)
        witnesses = [fixed | set(p) for p in product(*pairs)]
        assert all(can_extend(x & y) for x, y in combinations(witnesses, 2))
    return {"fibers": checked, "rejected": rejected, "pair_mixes": 4 * 28}


def auxiliary_checks():
    # Direct extension test for two segments of two edges each, with a
    # disabled edge between them. Both starts are true and both ends false.
    patterns = 0
    for switches in product(range(4), repeat=4):
        possible = False
        for x, y in product((0, 1), repeat=2):
            path = (1, x, 0, 1, y, 0)
            active = (*switches[:2], 0, *switches[2:])
            if all(
                not a or not u or v
                for a, u, v in zip(active, path[:-1], path[1:], strict=True)
            ):
                possible = True
                break
        assert possible == (0 in switches[:2] and 0 in switches[2:])
        patterns += possible
    assert patterns == 49
    # Exhaust every list of k+1 changes in a k-dimensional space for k<=3.
    vectors = 0
    for k in range(1, 4):
        assert 32 * k * k * (k + 1) + k - 1 <= 65 * k**3
        assert 4**k * 3 ** (8 * k) < 4 ** (8 * k)
        assert 2**k * (8 * k) ** k < (32 * k) ** k
        for changes in product(range(1 << k), repeat=k + 1):
            sums = [0]
            for delta in changes:
                sums += [v ^ delta for v in sums]
            assert 0 in sums[1:]
            vectors += 1
    return {"extendible": patterns, "change_lists": vectors}


def check():
    if not __debug__:
        raise RuntimeError("certificate checks require assertions")
    constants()
    return {**local(), "auxiliary": auxiliary_checks()}


if __name__ == "__main__":
    print(check())
