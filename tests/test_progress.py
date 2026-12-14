import json
import subprocess
import sys

import progress
from tests.test_research import (
    BOUND,
    GOOD,
    OBJECTION,
    TARGET,
    TERM,
    TEST,
    CampaignFixture,
    decision,
)


def sat_case(plan, lower="1", **kwargs):
    return dict(
        plan=plan, baseline="Coefficient at least one by h ≤ b.", lower=lower, **kwargs
    )


class Progress(CampaignFixture):
    def test_strongest_only_and_all_scheduled(self):
        first, blocked = self.plan(), self.plan(cap=0)
        key = progress.freeze(self.s, [sat_case(first), sat_case(blocked)])
        self.dispatch(
            first,
            decision("propose"),
            BOUND,
            TEST,
            decision("repair"),
            BOUND,
            TEST,
            decision("stop"),
        )
        rows = progress.report(self.s, key)
        self.assertEqual(rows["summary"]["pending"], 1)
        self.assertEqual(
            rows["summary"]["execution"],
            {"terminal": 1, "unfinished": 0, "unstarted": 1},
        )
        self.assertIsNone(rows["summary"]["L3"]["rate"])
        self.assertEqual(rows["cases"][0]["evidence"]["certified_lower"], "3/2")
        before = len(self.requests)
        raw = subprocess.check_output(
            [
                sys.executable,
                "progress.py",
                "--root",
                str(self.root),
                "report",
                key,
                "--close",
            ]
        )
        result = json.loads(raw)
        self.assertEqual(
            result["summary"]["grades"], {"P0": 1, "P1": 0, "P2": 1, "P3": 0}
        )
        self.assertEqual(result["summary"]["L3"]["rate"], 0.5)
        self.assertEqual(result["summary"]["P2+"]["rate"], 0.5)
        self.assertEqual(result["summary"]["L4"]["rate"], 0)
        self.assertIn("1/2 (50.0%)", "\n".join(progress.markdown(result)))
        self.assertEqual(len(self.requests), before)

    def test_baseline_and_exact_target(self):
        plans = [self.plan(cap=n, rounds=1) for n in (2000, 2100, 2200)]
        key = progress.freeze(
            self.s,
            [
                sat_case(plans[0], lower="3/2"),
                sat_case(plans[1], refute="3/2"),
                sat_case(plans[2], refute="4/3"),
            ],
        )
        for plan in plans:
            self.dispatch(plan, decision("propose"), BOUND, TEST, decision("stop"))
        rows = progress.report(self.s, key)["cases"]
        self.assertEqual([row["level"] for row in rows], ["P0", "P2", "P3"])

    def test_verified_progress_survives_failure_and_bad_tree_fails_closed(self):
        plan = self.plan()
        key = progress.freeze(self.s, [sat_case(plan)])
        run = self.dispatch(plan, decision("propose"), BOUND, TEST, {})
        self.assertTrue(run["records"][-1]["failed"])
        self.assertEqual(progress.report(self.s, key)["cases"][0]["level"], "P2")
        challenge = run["records"][2]
        challenge["measurements"][0]["tree"] = self.s.put(None)
        self.s.sql(
            "UPDATE research_steps SET record=? WHERE plan=? AND seq=3",
            (self.s.put(challenge), plan),
        )
        with self.assertRaisesRegex(ValueError, "wide leaf"):
            progress.report(self.s, key)

    def test_no_theorem_credit_for_written_review(self):
        from tests.test_research import EASY

        plan = self.plan(rounds=1)
        key = progress.freeze(self.s, [sat_case(plan)])
        self.dispatch(plan, decision("propose"), BOUND, EASY, GOOD, decision("stop"))
        self.assertEqual(progress.report(self.s, key)["cases"][0]["level"], "P0")

    def test_formal_proof_and_suspension(self):
        plan = self.plan(TARGET)
        key = progress.freeze(
            self.s,
            [
                {
                    "plan": plan,
                    "baseline": "Missing a named lemma for the main proof.",
                    "on_proof": "P1",
                }
            ],
        )
        self.dispatch(plan, decision("propose"), TERM, OBJECTION, GOOD)
        self.assertEqual(progress.report(self.s, key)["cases"][0]["level"], "P1")
        self.s.sql("UPDATE claims SET verdict='open', validation='suspended'")
        self.assertEqual(progress.report(self.s, key)["cases"][0]["level"], "P0")

    def test_calibration_separate(self):
        plan = self.plan(
            {
                "kind": "sat",
                "width": 4,
                "question": "Investigate the universal bound b ≤ h for width at most 4.",
            }
        )
        cohort = self.s.put(
            {"rules": "No discovery credit.", "plans": [{"plan": plan}]}
        )
        self.dispatch(plan, decision("propose"), BOUND, TEST, decision("stop"))
        report = progress.report(self.s, cohort)
        self.assertEqual(report["mode"], "calibration only")
        self.assertEqual(report["cases"][0]["level"], "P1")
        self.assertIn("No discovery credit", "\n".join(progress.markdown(report)))

    def test_freeze_guards(self):
        plan = self.plan()
        for schedule in (
            [],
            [sat_case(plan)] * 2,
            [sat_case(plan, lower="2", refute="1")],
            [dict(sat_case(plan), baseline="")],
        ):
            with self.assertRaises(ValueError):
                progress.freeze(self.s, schedule)
        self.dispatch(plan, decision("propose"), one=True)
        with self.assertRaisesRegex(ValueError, "fresh"):
            progress.freeze(self.s, [sat_case(plan)])

    def test_cutoff_preserves_interrupted_evidence(self):
        plan = self.plan()
        key = progress.freeze(self.s, [sat_case(plan)])
        for answer in (decision("propose"), BOUND, TEST):
            self.dispatch(plan, answer, one=True)
        self.assertIsNone(progress.report(self.s, key)["summary"]["L3"]["rate"])
        final = progress.report(self.s, key, closed=True)
        self.assertEqual(final["cases"][0]["execution"], "unfinished")
        self.assertEqual(final["summary"]["L3"]["rate"], 1)
        self.assertIsNone(progress.report(self.s, key)["summary"]["L3"]["rate"])
