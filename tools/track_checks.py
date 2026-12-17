"""Bounded, data-only checks of the four proposed witnesses. Never execute model text."""

from itertools import combinations, product

from lab.providers import integer, parse
from lab.sat import canonical, variables
from tools.three_sat import decide


def hard_sat(rows, frequent):
    if not 8 <= len(rows) <= 40:
        raise ValueError
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError
        for literal in row:
            integer(literal, -8, 8)
    f = canonical(rows)
    if len(f) != len(rows) or variables(f) != list(range(1, 9)):
        raise ValueError
    for assignment in product((False, True), repeat=8):
        if all(any(assignment[abs(x) - 1] == (x > 0) for x in c) for c in f):
            return {"passed": False, "reason": "satisfiable"}
    result = decide(f, frequent=frequent)
    return {
        "passed": not result["sat"] and result["splits"] >= (12 if frequent else 20),
        **result,
    }


def exact_two(rows):
    if not 1 <= len(rows) <= 7:
        raise ValueError
    # Signals are indexed from 1. Negative index denotes free inversion.
    signals = [0] + [sum(((a >> i) & 1) << a for a in range(16)) for i in range(4)]
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError
        op, x, y = row
        if op not in ("and", "or", "xor"):
            raise ValueError
        for wire in (x, y):
            integer(abs(integer(wire, -12, 12)), 1, len(signals) - 1)
        a, b = (signals[abs(w)] ^ (65535 if w < 0 else 0) for w in (x, y))
        signals.append({"and": a & b, "or": a | b, "xor": a ^ b}[op])
    goal = sum(1 << a for a in range(16) if a.bit_count() == 2)
    errors = (signals[-1] ^ goal).bit_count()
    return {
        "passed": errors == 0,
        "errors": errors,
        "gates": len(rows),
        "improved": errors == 0 and len(rows) < 7,
    }


def centers(rows):
    if len(rows) != 40:
        raise ValueError
    # A shared three-point event is identified by its three fixed coordinates,
    # their values, and the omitted corner. Compare its status in every tight guard.
    chosen = {}
    count = 0
    for group, (i, j) in enumerate(combinations(range(5), 2)):
        pair = (1 << i) | (1 << j)
        for v in range(4):
            x = integer(rows[4 * group + v], -1, 31)
            if x < 0:
                continue
            if x & pair != ((v // 2) << i | (v % 2) << j):
                raise ValueError
            count += 1
            for k in set(range(5)) - {i, j}:
                mask = pair | (1 << k)
                for corner in range(32):
                    if (corner ^ x) & pair:
                        continue
                    key = mask, corner
                    take = not ((corner ^ x) & mask) and corner != x
                    if chosen.setdefault(key, take) != take:
                        return {"passed": False, "reason": "conflict"}
    return {"passed": count >= 32, "tight": count, "improved": count >= 33}


def review(index, response):
    try:
        rows = parse(parse(response["text"])["result"])
        if not isinstance(rows, list):
            raise TypeError
        if index < 2:
            return hard_sat(rows, index == 1)
        return (exact_two, centers)[index - 2](rows)
    except (ValueError, TypeError, KeyError, IndexError, RecursionError, OverflowError):
        return {"passed": False, "reason": "invalid witness"}
