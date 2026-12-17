"""Offline checks for the two consumers of verified experiment sessions."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import agent_monitor
import cloud_floor


def session(ident, **changes):
    row = dict(id=ident, location="cloud_vm", department="效率部", role="子 Agent",
               work="research", state="running", start=90, end=None)
    return dict(row, **changes)


class ExperimentIntegration(unittest.TestCase):
    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.project / ".lab/cloud-trial"
        self.enterContext(patch("cloud_trial.ROOT", self.root))
        self.enterContext(patch("agent_monitor.time.time", return_value=100))
        self.enterContext(patch("funding.view", return_value=None))
        for name in ("codex_agents", "astra_agents", "funded_agents", "strong_agents"):
            self.enterContext(patch.object(agent_monitor, name, return_value=[]))
        self.trial = self.enterContext(patch("cloud_trial.view", return_value=None))
        self.registry = self.enterContext(patch("tools.vm_registry.sessions", return_value=[]))
        self.office = self.enterContext(patch("director_model.agents", return_value=[]))
        self.enterContext(patch("director_model.status", return_value={"state": "offline"}))
        self.sessions = self.enterContext(patch("tools.experiment_status.sessions", return_value=[]))

    def snapshot(self):
        return agent_monitor.snapshot(self.project, self.project)

    def test_running_experiment_reports_once_without_awarding_credit(self):
        self.sessions.return_value = [session("ea"), session("ea")]
        report = self.snapshot()
        self.sessions.assert_called_once_with(self.root, 100)
        self.assertEqual(report["vm_state"], "running")
        self.assertFalse(report["unavailable"])
        agent, = report["agents"]
        self.assertEqual(agent["id"], "ea")
        self.assertFalse({"rating", "speed_score", "review_key", "assignment"} & agent.keys())
        self.assertFalse({"performance", "rework"} & report.keys())

    def test_missing_or_finished_experiments_do_not_change_other_sources(self):
        self.assertEqual(self.snapshot()["vm_state"], "idle")
        self.sessions.return_value = [session("ea", state="done", end=98)]
        self.assertEqual(self.snapshot()["vm_state"], "idle")
        self.assertEqual(cloud_floor.count(100), 0)
        self.trial.return_value = {"state": "running"}
        self.registry.return_value = [session("eb")]
        self.sessions.return_value = []
        report = self.snapshot()
        self.assertEqual(report["vm_state"], "running")
        self.assertEqual([a["id"] for a in report["agents"]], ["eb"])

    def test_independent_sources_preserve_valid_sessions_on_error(self):
        self.trial.side_effect = ValueError
        self.sessions.return_value = [session("ea")]
        report = self.snapshot()
        self.assertEqual(report["vm_state"], "running")
        self.assertIn("云 VM", report["unavailable"])
        self.assertEqual([a["id"] for a in report["agents"]], ["ea"])
        self.trial.side_effect = None
        self.office.return_value = [session("eb")]
        self.sessions.side_effect = OSError
        report = self.snapshot()
        self.assertIn("云端实验", report["unavailable"])
        self.assertEqual([a["id"] for a in report["agents"]], ["eb"])

    def test_floor_requires_live_research_subagents_with_distinct_ids(self):
        invalid = [dict(location="api"), dict(location="local"), dict(role="主 Agent"),
                   dict(department="理论研究部"), dict(work="review"), dict(qc=True),
                   dict(state="attention"), dict(state="done"), dict(end=95), dict(id="")]
        self.sessions.return_value = [
            session("ea"), session("ea"), session("eb", qc=False),
            *[session(str(i), **row) for i, row in enumerate(invalid)],
        ]
        self.assertEqual(cloud_floor.count(100), 2)
        self.sessions.assert_called_once_with(self.root, 100)

    def test_shared_ids_count_once_across_vm_sources(self):
        key = "a" * 64
        ident = hashlib.sha256(f"vm:{key}:0".encode()).hexdigest()[:8]
        self.office.return_value = [session("ea")]
        self.registry.return_value = [session(ident), session("ec")]
        self.sessions.return_value = [session("ea"), session(ident), session("eb")]
        self.assertEqual(len(self.snapshot()["agents"]), 4)
        self.trial.return_value = dict(state="running", agents=True, sessions=10, key=key)
        job = dict(key=key, decision="approved", instance_id="test", started=85)
        data = dict(at=99, rows=[[i, 90, 1, None, None] for i in (0, 1)])
        with patch.object(Path, "exists", return_value=True), \
                patch("cloud_trial.read", side_effect=[job, data]):
            self.assertEqual(cloud_floor.count(100), 4)

    def test_existing_unknown_count_is_not_replaced_by_experiments(self):
        self.sessions.return_value = [session("ea")]
        with patch("cloud_floor.trial_count", return_value=None):
            self.assertIsNone(cloud_floor.count(100))
        self.office.return_value = None
        self.assertIsNone(cloud_floor.count(100))
