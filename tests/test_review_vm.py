"""Offline reviewer lease tests with synthetic IDs, telemetry and verifier."""
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cloud_trial as cloud
from tools import vm_registry


class ReviewVM(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.work = self.root / "stub.py"
        self.work.write_text("print('test reviewer')\n")
        self.module = SimpleNamespace(
            INPUT_IDS=[f"review:{i}" for i in range(20)],
            LABELS=[f"方向 {i}" for i in range(20)], verify=Mock(return_value=True))
        self.enterContext(patch.dict(sys.modules, {"tools.vm_reviewers": self.module}))
        self.enterContext(patch.object(cloud, "REVIEWER_WORK", self.work))
        self.enterContext(patch.object(cloud, "_command", return_value="test-project"))
        self.launch = self.enterContext(patch.object(cloud, "_launch"))
        self.key = cloud.prepare(self.root, reviewers=True)
        self.folder, self.plan = cloud._load(self.root, self.key)

    def test_scope_and_expiry_on_input_change(self):
        self.assertTrue(cloud.view(self.root)["reviewers"])
        self.assertTrue(self.plan["agents"])
        self.assertNotIn("overlap", self.plan)
        self.assertEqual(self.plan["problem_ids"], self.module.INPUT_IDS)
        self.assertEqual(self.plan["labels"], self.module.LABELS)
        self.assertEqual([self.plan[k] for k in ("sessions", "machine", "minutes", "estimate_usd", "budget_usd")],
                         [20, "n2-custom-14-14336", 30, .27, .32])
        source = cloud.source(self.key, self.root)
        subprocess.run(["bash", "-n"], input=source.encode(), check=True)
        self.assertTrue(source.strip().endswith("python3 -I -u vm_reviewers.py'"))
        for path in [*cloud.AGENT_FILES.values(), self.work]:
            self.assertIn(path.read_text(), source)
        self.module.INPUT_IDS[1] = "new"
        self.assertEqual(cloud.view(self.root)["state"], "stale")
        self.module.INPUT_IDS[1] = "review:1"
        self.work.write_text("pass")
        self.assertEqual(cloud.view(self.root)["state"], "stale")
        self.launch.assert_not_called()

    def test_receipt_selects_reviewer_and_blocks_reuse(self):
        cloud.action(self.key, "approved", self.root, automatic=True)
        self.launch.assert_called_once()
        with patch.object(cloud, "_create", return_value="123"), \
                patch.object(cloud, "_collect", return_value=dict(status="found")), \
                patch.object(cloud, "_cleanup"):
            cloud.execute(self.key, self.root)
        self.module.verify.assert_called_once_with(dict(status="found"))
        self.assertEqual(cloud.view(self.root)["state"], "finished")
        self.work.write_text("print('different wrapper')\n")
        with self.assertRaisesRegex(ValueError, "already approved"):
            cloud.prepare(self.root, reviewers=True)
        with self.assertRaisesRegex(ValueError, "select one workload"):
            cloud.prepare(self.root, reviewers=True, agents=True)

    def test_review_sessions_have_their_own_department_and_call_ceiling(self):
        job = dict(key=self.key, started=10, state="running", instance_id="123", decision="approved")
        cloud.save(self.folder / "job.json", job)
        current = cloud.view(self.root)
        path = self.folder / "sessions.json"
        cloud.save(path, dict(at=15, rows=[[1, 12, 1, None, None], [2, 13, 2, 14, True]]))
        live, done = vm_registry.sessions(self.root, current, 20)
        self.assertEqual((live["work"], live["department"], live["task"]),
                         ("review", "验证审计部", "交付验收 · 方向 1"))
        self.assertEqual(done["state"], "done")
        self.assertEqual(list(vm_registry.sessions(self.root, current, 60)), [done])
        cloud.save(path, dict(at=15, rows=[[1, 12, 3, 14, True]]))
        with self.assertRaisesRegex(ValueError, "invalid VM telemetry"):
            list(vm_registry.sessions(self.root, current, 20))
