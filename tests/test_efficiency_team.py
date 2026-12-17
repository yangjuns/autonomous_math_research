import unittest

import efficiency_team as team
from monitor import proof_snapshot
from tools import local_controls


class EfficiencyTeamTests(unittest.TestCase):
    def assessment(self, *points):
        record = {
            "started": "2026-12-01T00:00:00+00:00",
            "reviews": [
                {
                    "at": f"2026-12-{day:02}T00:00:00+00:00",
                    "points": p,
                    "spent_nusd": 10**12,
                }
                for day, p in zip((3, 5, 6), points)
            ],
        }
        return team.assessment(record, proof_snapshot, "2026-12-04T00:00:00+00:00")

    def test_waiting_zero_and_positive(self):
        self.assertIsNone(self.assessment(0)["daily_points"])
        self.assertIsNone(self.assessment(0)["improved"])
        same = self.assessment(0, 0)
        self.assertEqual(same["change"], 0)
        self.assertFalse(same["improved"])
        positive = self.assessment(0, 1)
        self.assertEqual(positive["change"], 1)
        self.assertTrue(positive["improved"])

    def test_joint_baseline_stays_fixed_after_first_credit(self):
        record = dict(started="2026-12-13T23:42:40-08:00", reviews=[
            dict(at="2026-12-15T22:26:00-08:00", points=0, spent_nusd=70_533_824_600),
            dict(at=team.FORECAST_BASELINE, points=0, spent_nusd=78_060_964_600),
        ])
        initial = team.assessment(record, proof_snapshot)
        self.assertEqual(initial["overall_score"], 0)
        self.assertEqual(initial["forecast"]["basis"], "model")
        baseline = initial["forecast_baseline"]
        self.assertEqual(round(baseline["remaining_days"], 2), 393.21)
        self.assertEqual(round(baseline["remaining_usd"], 2), 15612.19)
        record["reviews"].append(dict(at="2026-12-16T23:42:40-08:00", points=1, spent_nusd=80_000_000_000))
        after = team.assessment(record, proof_snapshot)
        self.assertEqual(after["forecast_baseline"], baseline)
        self.assertEqual(after["forecast"]["basis"], "observed")
        self.assertAlmostEqual(after["overall_score"], 36.4)
        self.assertEqual(after["score_text"], "36.4 分")

    def test_net_rate_not_cumulative_or_peak(self):
        report = self.assessment(2, 6, 3)
        self.assertEqual(report["baseline"], 1)
        self.assertEqual(report["daily_points"], 0.5)
        self.assertEqual(report["change"], -0.5)
        self.assertFalse(report["improved"])
        self.assertEqual(self.assessment(2, 3, 0)["daily_points"], -1)
        self.assertFalse(self.assessment(0, 2, 0)["improved"])

    def test_roster_is_not_a_nickname_or_a_grade(self):
        self.assertEqual(len(team.MEMBERS), 10)
        self.assertTrue(team.RETIRED.isdisjoint(team.MEMBERS))
        original = {
            "name": "same",
            "role": "子 Agent",
            "department": "效率部",
            "parent": team.LEAD,
        }
        member = next(iter(team.MEMBERS))
        records = [
            dict(original, id=k) for k in (member, next(iter(team.RETIRED)), "other")
        ]
        records.append(dict(original, id=member, parent="elsewhere"))
        team.roster(records)
        self.assertEqual(
            [a.get("team") for a in records], ["current", "retired", None, None]
        )
        self.assertTrue(all("rating" not in record for record in records))

    def test_local_witnesses_are_rechecked_in_original_order(self):
        controls = list(local_controls.replay())
        self.assertEqual([r["index"] for r in controls], list(range(100)))
        for r in controls:
            self.assertTrue(r["improved"], r["index"])
            self.assertGreater(r["score"], r["baseline"])
