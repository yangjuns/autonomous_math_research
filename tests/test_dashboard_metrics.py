import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import monitor


class DashboardMetrics(unittest.TestCase):
    def test_initial_costs_use_same_totals_as_live_sync(self):
        totals = dict(spent=78_060_964_600, held=27_642_592_000,
                      latest_approved=dict(cap=471_860_000_000, spent=7_527_140_000))
        with patch.object(monitor, "snapshot", return_value={"finances": totals}):
            home = monitor.dashboard_page("/").decode()
        for field, amount in (("spentAll", "78.06"), ("heldAll", "27.64"),
                              ("approvedCap", "471.86"), ("batchSpent", "7.53")):
            self.assertIn(f'id="{field}">${amount}</b>', home)

    def test_cloud_estimate_stays_separate_from_charges_and_holds(self):
        with tempfile.TemporaryDirectory() as temp:
            lab = Path(temp)
            root = lab / "cloud-trial"
            cloud = monitor.cloud_trial
            with patch.object(cloud, "_command", return_value="test-project"):
                key = cloud.prepare(root, branch=True)
            for state, instance, expected in (("starting", None, 0), ("running", "123", 0.57),
                                               ("finished", "123", 0.57)):
                cloud.save(root / key / "job.json", dict(key=key, decision="approved",
                           state=state, instance_id=instance))
                costs = monitor.finances(lab, 100, 200, 1)
                self.assertEqual((costs["spent"], costs["held"]), (100, 200))
                self.assertEqual(costs["cloud_estimate_usd"], expected)
                self.assertEqual(costs["approved_cap"], 0)

    def test_proof_snapshot_is_read_only(self):
        page = monitor.dashboard_page("/").decode()
        self.assertIn('id="proof-progress"', page)
        record = {
            "started": "2026-12-13T12:00:00+00:00",
            "reviews": [{
                "at": "2026-12-15T12:00:00+00:00",
                "points": 0,
                "spent_nusd": 7_000_000_000,
            }],
        }
        # Recent search results, literature counts and spending cannot earn
        # proof credit. Only a recorded review can supply a score.
        proof = monitor.proof_snapshot(record)
        self.assertEqual(proof["points"], 0)
        self.assertEqual(proof["daily_points"], 0)
        self.assertEqual(proof["estimate_basis"], "model")
        self.assertEqual(proof["remaining_days"], 400)
        self.assertEqual(proof["remaining_usd"], 1400)
        record["reviews"][0]["points"] = 2
        observed = monitor.proof_snapshot(record)
        self.assertEqual(observed["estimate_basis"], "observed")
        self.assertEqual(observed["remaining_days"], 98)
        self.assertEqual(observed["remaining_usd"], 343)
        record["reviews"][0]["points"] = 100
        self.assertEqual(monitor.proof_snapshot(record)["remaining_days"], 0)
        self.assertNotIn("widthChange", page)
        self.assertNotIn("route-score", page)
        self.assertNotIn("goal-summary", page)
        self.assertNotIn("increment", page)
        script = (monitor.BASE / "dashboard/proof.js").read_text()
        self.assertIn("lab-status", script)
        self.assertIn("proof:", script)
        self.assertNotIn("metrics.", script)
        self.assertNotIn("fetch(", script)

    def test_estimates_use_only_reviewed_progress_and_matching_costs(self):
        review = {"at": "2026-12-17T12:00:00-08:00", "points": 0, "spent_nusd": 80_000_000_000}
        record = {"started": "2026-12-15T12:00:00-08:00", "reviews": [review]}
        zero = monitor.proof_snapshot(record)
        self.assertEqual(zero["daily_points"], 0)
        self.assertEqual(zero["days_per_point"], 4)
        self.assertEqual(zero["usd_per_point"], 160)
        self.assertEqual(zero["remaining_days"], 400)
        self.assertEqual(zero["remaining_usd"], 16000)
        record["reviews"].append(dict(review, points=4))
        current = monitor.proof_snapshot(record)
        self.assertEqual(current["daily_points"], 2)
        self.assertEqual(current["days_per_point"], 0.5)
        self.assertEqual(current["usd_per_point"], 20)
        self.assertEqual(current["remaining_days"], 48)
        self.assertEqual(current["remaining_usd"], 1920)
        record["reviews"].append(dict(review, points=100))
        self.assertEqual(monitor.proof_snapshot(record)["remaining_days"], 0)

    def test_deduplicate_and_grade_against_each_target(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "night"
            root.mkdir()
            (root / "start").write_text("100")
            (root / "series-end.json").write_text('{"ended":172900}')
            for stage in monitor.STAGES:
                directory = root / stage
                directory.mkdir()
                tasks = []
                # Same pair number in a different stage is a different question.
                for i, mode in enumerate(("team", "solo")):
                    task = {
                        "id": str(i) * 24,
                        "pair": 1,
                        "mode": mode,
                        "criteria": {"lower": "1"},
                    }
                    tasks.append(task)
                    if stage == "extended":
                        task["criteria"]["refute"] = "2"
                    if stage == "long":
                        continue
                    case = directory / task["id"]
                    case.mkdir()
                    at = 170000 if i else 1000
                    (case / "start.json").write_text("100")
                    (case / "end.json").write_text(str(at))
                    level = 3 if stage == "ablation" and i else 2
                    if stage == "ablation" and not i:
                        level = 0
                    (case / "grade.json").write_text(
                        json.dumps({"level": level, "score": "1"})
                    )
                    (case / "outcome.json").write_text(
                        json.dumps(
                            {
                                "attempts": [],
                                "finish": at,
                                "cost": 1_000_000_000,
                                "held_nusd": 2_000_000_000,
                            }
                        )
                    )
                (directory / "schedule.json").write_text(
                    json.dumps({"schedule": tasks})
                )
            with (
                patch.object(monitor, "ledger", return_value=(2_000_000_000, 0, 1)),
                patch.object(monitor.time, "time", return_value=180000),
            ):
                m = monitor.snapshot(root)["metrics"]
            self.assertEqual((m["met"], m["total"]), (2, 4))
            self.assertEqual(m["percent"], 50)
            self.assertEqual(m["recent_points"], 25)
            self.assertEqual(m["hours"], 48)
            self.assertEqual(m["daily_points"], 25)
            self.assertEqual(m["usd_per_point"], 0.2)

    def test_missing_denominators(self):
        empty = monitor.goal_metrics({}, 10, None, 10, 10)
        for field in ("percent", "daily_points", "recent_points", "usd_per_point"):
            self.assertIsNone(empty[field])
        waiting = monitor.goal_metrics({1: None}, 10, 10, 10, 10)
        self.assertIsNone(waiting["usd_per_point"])
        self.assertIsNone(waiting["daily_points"])
        self.assertEqual(waiting["percent"], 0)
