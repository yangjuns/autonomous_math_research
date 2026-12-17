import tempfile
import unittest
from fractions import Fraction
from itertools import combinations, product
from unittest.mock import patch

import local_search
from lab import research, research_sat, sat
from tests.test_research import (
    BOUND,
    EASY,
    FAILURE,
    GOOD,
    SAT,
    TARGET,
    TEST,
    CampaignFixture,
    decision,
)


class Extensions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.binary = local_search.compile_solver(tmp.name)

    def test_small_search_matches_exhaustive(self):
        # No symmetry or pruning in this independent reference search.
        clauses = [
            list(c)
            for k in (3, 4)
            for ids in combinations(range(1, 5), k)
            for c in product(*[(v, -v) for v in ids])
        ]
        for core in ([[1, 2, 3], [-1, 2, 4]], [[-1, -2, -3], [1, -2, 3, -4]]):
            best = Fraction(1)
            for x, y in combinations(clauses, 2):
                formula = core + [x, y]
                best = max(
                    best, Fraction(len(sat.coverage(formula)), sat.adaptive(formula)[0])
                )
            result = local_search.extension(self.binary, core, 4, 4)
            self.assertEqual(Fraction(result["score"]), best)
            self.assertEqual(result["clauses"][:2], core)

    def test_fresh_variables_and_signs(self):
        core = [[-8, 3, -1, 7], [8, -3, 1, -7]]
        r = local_search.extension(self.binary, core, 4)
        self.assertEqual(r["score"], "3/2")
        self.assertEqual(r["clauses"][:2], core)
        self.assertEqual(len(sat.fixed(r["clauses"])), r["b"])

    def test_invalid_core(self):
        for core in ([[1, 2, 3]], [[1, 2, 3], [1, 3, 2]], [[1, 2, 3], [-1, 2, 14]]):
            with self.assertRaises(ValueError):
                local_search.extension(self.binary, core, 4)

    def test_unresolved_term(self):
        self.assertEqual(
            local_search.batch([{"lean": "∀ A B : Prop, A → B"}], 1)[0]["status"],
            "unresolved",
        )


class Reuse(CampaignFixture):
    def test_same_formula_new_threshold_after_restart(self):
        key = self.plan()
        first = {**decision("propose"), "examples": [FAILURE]}
        self.dispatch(key, first, one=True)
        self.restart()
        with patch.object(research_sat, "_worker", side_effect=AssertionError):
            result = self.dispatch(
                key,
                {**BOUND, "p": 2},
                TEST,
                GOOD,
                decision("repair"),
                BOUND,
                TEST,
                decision("stop"),
            )
        self.assertNotIn("witness", result["records"][2])
        self.assertEqual(
            self.s.read(result["records"][6]["witness"])["fixed_through"], 2
        )
        slots = self.s.sql("select count(*) from research_checks").fetchone()[0]
        self.assertEqual(slots, 3)
        with patch.object(
            research_sat, "_worker", wraps=research_sat._worker
        ) as worker:
            self.dispatch(self.plan(cap=2900), first, one=True)
        self.assertEqual(worker.call_count, 1)

    def test_large_violation_replayed_in_worker(self):
        big = [[1, 2, 3, 4, 5], [-1, 6, 7, 8, 9]]
        key = self.plan({**SAT, "width": 5})
        self.dispatch(key, {**decision("propose"), "examples": [big]}, one=True)
        with patch.object(
            research_sat, "_worker", wraps=research_sat._worker
        ) as worker:
            result = self.dispatch(key, BOUND, EASY, decision("stop"))
        self.assertEqual(worker.call_count, 1)
        self.assertEqual(worker.call_args.args[-1], (1, 1))
        self.assertIn("witness", result["records"][2])


class LocalClose(CampaignFixture):
    def test_final_review_and_restart(self):
        plan = research.plan(self.s, SAT, self.agent, 1, 3000, local_close=True)
        self.assertEqual(plan["max_calls"], 4)
        key = self.s.put(plan)
        result = self.dispatch(key, decision("propose"), BOUND, EASY, GOOD)
        self.assertEqual(result["records"][-1]["role"], "review")
        self.assertTrue(result["records"][-1]["closed_locally"])
        self.assertEqual(
            next(iter(result["claims"].values()))["verdict"], "candidate proof"
        )
        self.assertIn("still needs a proof", (self.root / "note.md").read_text())
        self.restart()
        self.assertEqual(self.dispatch(key)["stop"], "round limit")
        self.assertEqual(len(self.requests), 4)

    def test_repair_retains_replay(self):
        key = self.s.put(
            research.plan(self.s, SAT, self.agent, 2, 3000, local_close=True)
        )
        result = self.dispatch(
            key, decision("propose"), BOUND, TEST, decision("repair"), BOUND, EASY
        )
        self.assertEqual(result["calls"], 6)
        self.assertTrue(result["records"][-1]["closed_locally"])
        self.assertIn("witness", result["records"][-1])
        self.assertEqual(
            [r["verdict"] for r in result["claims"].values()], ["refuted", "refuted"]
        )
        self.assertIn("refuted by replay", (self.root / "note.md").read_text())

    def test_pinned_policy(self):
        with self.assertRaises(ValueError):
            research.plan(self.s, TARGET, self.agent, 1, 3000, local_close=True)
        with self.assertRaises(ValueError):
            research.plan(
                self.s, SAT, self.agent, 1, 3000, local_close=True, max_calls=5
            )
        key = self.s.put(
            research.plan(self.s, SAT, self.agent, 1, 3000, local_close=True)
        )
        self.dispatch(key, decision("propose"), {})
        with self.assertRaises(ValueError):
            research.plan(self.s, SAT, self.agent, 1, 3000, continue_from=key)


if __name__ == "__main__":
    unittest.main()
