"""Synthetic VM receipts only. No GCE command, model or deployment."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent_monitor
import cloud_trial
from tools.vm_registry import validate


class RegistryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.root = self.project / ".lab/cloud-trial"
        self.plan = {"agents": True, "project": "secret-project", "script": "secret-program",
                     "zone": "zone", "machine": "machine", "minutes": 30, "estimate_usd": 0.57,
                     "name": "example", "expires": 3000, "script_sha256": "a" * 64}
        self.key = cloud_trial.digest(cloud_trial.encode(self.plan))
        self.folder = self.root / self.key
        self.folder.mkdir(parents=True)
        cloud_trial.save(self.folder / "plan.json", self.plan)
        cloud_trial.save(self.root / "current.json", self.key)
        self.job = dict(key=self.key, decision="approved", started=1000,
                        state="running", instance_id="secret-instance")
        cloud_trial.save(self.folder / "job.json", self.job)

    def report(self, now=1100):
        with patch("agent_monitor.time.time", return_value=now):
            result = agent_monitor.snapshot(self.project, self.project)
        self.assertNotIn("secret", json.dumps(result))
        self.assertNotIn(self.key, json.dumps(result))
        return result

    def test_real_seats_only(self):
        self.assertFalse(self.report()["agents"])
        rows = [[i, 1020, 1, None, None] for i in range(10)]
        cloud_trial.save(self.folder / "sessions.json", dict(at=1065, rows=rows))
        people = self.report()["agents"]
        self.assertEqual(len({a["id"] for a in people}), 10)
        for a in people:
            self.assertEqual((a["location"], a["department"], a["role"], a["state"]),
                             ("cloud_vm", "效率部", "子 Agent", "running"))
        self.assertFalse(self.report(1101)["agents"])
        for changes in (dict(decision="declined"), dict(instance_id=None), dict(state="finished")):
            cloud_trial.save(self.folder / "job.json", dict(self.job, **changes))
            self.assertFalse(self.report()["agents"])

    def test_retain_finished_without_unearned_credit(self):
        rows = [[1, 1020, 2, 1050, True], [2, 1021, 0, 1052, False], [3, 1024, 0, None, None]]
        cloud_trial.save(self.folder / "sessions.json", dict(at=1095, rows=rows))
        current = self.report()["agents"]
        self.assertEqual([a["state"] for a in current], ["done", "attention", "running"])
        self.assertNotIn("rating", current[0])
        self.assertEqual([a["duration_seconds"] for a in current], [30, None, None])
        self.assertEqual(self.report(1200)["agents"], current[:2])
        with patch("cloud_trial.view", return_value={"key": "b" * 64, "state": "running"}):
            self.assertEqual(self.report()["agents"], current[:2])

    def test_invalid_records_drop_whole_snapshot(self):
        row = [0, 1020, 1, None, None]
        for rows in ([row, row], [[True, *row[1:]]], [[10, *row[1:]]],
                     [[0, 1002, 1, 1001, False]], [[0, 1010, 1, 1015, True]],
                     [[0, 1010, 4, None, None]], [[0, 1010, 0, None, True]], [[0]]):
            self.assertFalse(validate(dict(at=1080, rows=rows), 1000, 1100))
        for at in (900, 1101, True, float("nan"), float("inf"), "malformed"):
            self.assertFalse(validate(dict(at=at, rows=[row]), 1000, 1100))
        cloud_trial.save(self.folder / "sessions.json", dict(at=1080, rows=[row, row]))
        report = self.report()
        self.assertFalse(report["agents"])
        self.assertIn("云 VM", report["unavailable"])
