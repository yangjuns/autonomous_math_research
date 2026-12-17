"""Compare every search counter with the original tuple implementation."""

import random
import unittest
from itertools import product

from lab.sat import canonical
from tools import three_sat


class SatEfficiency(unittest.TestCase):
    def compare(self, clauses):
        for reuse, frequent in product((False, True), repeat=2):
            self.assertEqual(
                three_sat.decide(clauses, reuse, frequent=frequent),
                three_sat._sparse(canonical(clauses), reuse, frequent),
                (clauses, reuse, frequent),
            )

    def test_restriction_collisions_and_contradictions(self):
        for clauses in (
            [],
            [()],
            [(1,), (-1,)],
            [(1,), (2, 3), (-1, 2, 3), (3, 2), (2, -3)],
            three_sat.chains(5),
            three_sat.distinct(5),
        ):
            self.compare(clauses)

    def test_random_mixed_width(self):
        rng = random.Random(601)
        for _ in range(120):
            clauses = []
            for _ in range(rng.randint(2, 32)):
                width = rng.choice((2, 3, 3))
                ids = rng.sample((1, 4, 9, 10, 27, 10**7), width)
                clauses.append(tuple(x * rng.choice((-1, 1)) for x in ids))
            self.compare(clauses)

    def test_large_formula_and_invalid_input(self):
        self.compare([()] + [(x,) for x in range(1, 1026)])
        for clauses in ([(0,)], [(1, -1)], [(1, 2, 3, 4)]):
            with self.assertRaises(ValueError):
                three_sat.decide(clauses)
