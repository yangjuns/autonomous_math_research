"""Construct and verify a finite control at every paid boundary, offline."""

import json
import unittest
from itertools import combinations, product

from tools.scale_trials import QUESTIONS, TASKS, review

NUMBERS = (
    (7, 24, 54, 55, 85, 95, 100),
    (4, 36, 65, 90, 113, 123, 169),
    (4, 14, 45, 68, 139, 167, 263),
    (17, 79, 107, 113, 120, 195, 209),
    (8, 22, 27, 32, 46, 67, 95, 123),
    (1, 6, 31, 56, 73, 123, 132, 178),
    (3, 42, 52, 62, 83, 90, 134, 234),
    (6, 32, 79, 119, 124, 125, 172, 183),
    (7, 31, 35, 40, 46, 54, 60, 67, 80),
    (26, 30, 37, 42, 85, 86, 93, 97, 104),
    (9, 18, 33, 42, 56, 105, 117, 121, 199),
    (15, 19, 44, 94, 102, 109, 136, 155, 166),
    (13, 18, 31, 33, 34, 35, 53, 66, 68, 69),
    (4, 20, 42, 43, 52, 53, 61, 63, 94, 168),
    (27, 37, 46, 57, 64, 68, 72, 83, 121, 125),
    (26, 31, 38, 63, 68, 84, 96, 119, 152, 163),
    (2, 10, 12, 21, 33, 42, 43, 62, 64, 65, 66),
    (8, 21, 28, 29, 44, 57, 65, 73, 80, 93, 102),
    (14, 25, 32, 38, 50, 57, 63, 76, 101, 106, 138),
    (16, 25, 34, 44, 67, 68, 93, 109, 112, 118, 154),
)


def sat(n, m):
    z = n - 2
    core = [(z * a, (z + 1) * b, n * c) for a, b, c in product((-1, 1), repeat=3)]
    extra = [
        (s, s * u, s * v) for s in (1, -1) for u, v in combinations(range(2, z), 2)
    ]
    return (core + [(1, z - 1, z)] + extra)[:m]


def ring(offset, size):
    return [(i + offset, (i + 1) % size + offset) for i in range(size)]


def coloring(n):
    size = n - 3 if n % 2 else n
    wheel = ring(1, size - 1) + [(0, i) for i in range(1, size)]
    if size == n:
        return wheel
    # Join the wheel and K4 at one vertex, replacing two edges by one.
    return (
        wheel[1:]
        + [(1, size + 1), (1, size + 2), (2, size)]
        + list(combinations(range(size, n), 2))
    )


def cycle(n):
    return [ring(0, n) + [(0, 4)], ring(0, 4) + ring(4, n - 4) + [(0, 4)]]


def clique(n, k, _edges):
    tail = [(0, 2 * k)] + [(i, i + 1) for i in range(2 * k, n - 1)] if n > 2 * k else []
    return [
        list(combinations(range(k), 2))
        + list(combinations(range(k, 2 * k), 2))
        + [(0, k)]
        + tail,
        [(i, j + k) for i in range(k) for j in range(k) if i != j or i == 0] + tail,
    ]


def circuit(counts):
    gates = []

    def gate(op, x, y):
        gates.append([op, x, y])
        return 6 + len(gates)

    def adder(x, y, z):
        tmp = gate("xor", x, y)
        return gate("xor", tmp, z), gate("or", gate("and", x, y), gate("and", tmp, z))

    a, b = adder(1, 2, 3)
    c, d = adder(4, 5, 6)
    low = gate("xor", a, c)
    mid, high = adder(b, d, gate("and", a, c))
    current = None
    for number in counts:
        i, j, k = [v if number >> p & 1 else -v for p, v in enumerate([low, mid, high])]
        term = gate("and", i, gate("and", j, k))
        current = term if current is None else gate("or", current, term)
    return gates


def response(data):
    return {"text": json.dumps({"result": json.dumps(data)})}


class ScaleTrials(unittest.TestCase):
    def test_all_controls(self):
        self.assertEqual(len(set(QUESTIONS)), 100)
        controls = {
            "sat": sat,
            "coloring": coloring,
            "clique": clique,
            "cycle": cycle,
            "circuit": circuit,
        }
        for i, (_, check, args, _) in enumerate(TASKS):
            with self.subTest(i=i):
                baseline = (
                    NUMBERS[i - 60]
                    if check.__name__ == "subset"
                    else controls[check.__name__](*args)
                )
                answer = review(i, response(baseline))
                self.assertTrue(answer["passed"], answer)
                self.assertFalse(answer["improved"], answer)
                self.assertEqual(answer["value"], answer["baseline"])

    def test_malformed(self):
        for i in range(100):
            for data in [[], [True], [[1, 2, 3]] * 1000, ["exec"], None, [{}]]:
                self.assertFalse(review(i, response(data))["passed"])
        for i in [-1, 100, True]:
            self.assertFalse(review(i, response(circuit((1,))))["passed"])

    def test_same_answer_does_not_distinguish(self):
        for index in (30, 40):
            self.assertFalse(
                review(index, response([ring(0, TASKS[index][2][0])] * 2))["passed"]
            )

    def test_improvement(self):
        # Join K4 and K7 at one vertex instead and match degrees on a cycle.
        k4 = list(combinations(range(4), 2))
        k7 = list(combinations(range(3, 10), 2))
        original = k4 + k7
        switched = [e for e in original if e not in [(0, 1), (4, 5)]] + [(0, 4), (1, 5)]
        result = review(32, response([original, switched]))
        self.assertTrue(result["improved"], result)
