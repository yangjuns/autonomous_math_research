"""No network access, credentials or real VMs are used in these tests."""

import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cloud_trial as cloud


class CloudTrial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "plans"
        self.work = Path(tmp.name) / "work.py"
        self.work.write_text("print('demo')\n")
        self.enterContext(patch.object(cloud, "WORK", self.work))
        self.command = self.enterContext(
            patch.object(cloud, "_command", return_value="test-project")
        )
        self.launch = self.enterContext(patch.object(cloud.subprocess, "Popen"))
        self.assertIsNone(cloud.view(self.root))
        self.key = cloud.prepare(self.root)
        self.folder = self.root / self.key
        self.command.assert_called_once()
        self.assertEqual(
            self.command.call_args.args[1:], ("config", "get-value", "project")
        )
        self.command.reset_mock()
        self.verify = Mock(return_value=True)
        self.enterContext(
            patch.dict(
                "sys.modules", {"tools.cloud_work": SimpleNamespace(verify=self.verify)}
            )
        )

    def test_decline_no_launch(self):
        self.assertEqual(cloud.source(self.key, self.root), self.work.read_text())
        self.assertNotIn("script", cloud.view(self.root))
        with self.assertRaises(ValueError):
            cloud.action("a" * 64, "approved", self.root)
        with self.assertRaises(ValueError):
            cloud.action(self.key, "start", self.root)
        cloud.action(self.key, "declined", self.root)
        with self.assertRaises(ValueError):
            cloud.action(self.key, "approved", self.root)
        with self.assertRaises(PermissionError):
            cloud.execute(self.key, self.root)
        cloud.recover_start(self.root)
        self.launch.assert_not_called()
        self.command.assert_not_called()

    def test_tamper_or_expiry_disallows_approval(self):
        with patch.object(cloud.time, "time", return_value=10**11):
            self.assertEqual(cloud.view(self.root)["state"], "expired")
            with self.assertRaises(ValueError):
                cloud.action(self.key, "approved", self.root)
        self.work.write_text("print('changed')")
        self.assertEqual(cloud.view(self.root)["state"], "stale")
        with self.assertRaises(ValueError):
            cloud.action(self.key, "approved", self.root)
        path = self.folder / "plan.json"
        cloud.save(path, dict(cloud.read(path), machine="larger"))
        with self.assertRaises(ValueError):
            cloud.view(self.root)
        self.launch.assert_not_called()

    def test_branch_scope_and_frozen_helper(self):
        cloud.action(self.key, "declined", self.root)
        key = cloud.prepare(self.root, branch=True)
        view = cloud.view(self.root)
        self.assertEqual(view["machine"], "n2-custom-30-30720")
        self.assertEqual((view["estimate_usd"], view["budget_usd"]), (0.57, 0.60))
        self.assertIn("30 路", view["summary"])
        script = cloud.source(key, self.root)
        self.assertIn(self.work.read_text(), script)
        self.assertIn(cloud.BRANCH_WORK.read_text(), script)
        self.work.write_text("print('new helper')\n")
        self.assertEqual(cloud.view(self.root)["state"], "stale")
        with self.assertRaises(ValueError):
            cloud.action(key, "approved", self.root)
        self.launch.assert_not_called()

    def test_branch_approval_selects_frozen_scope_and_verifier(self):
        cloud.action(self.key, "declined", self.root)
        key = cloud.prepare(self.root, branch=True)
        self.command.reset_mock()
        cloud.action(key, "approved", self.root)
        self.mock_cloud()
        verify = Mock(return_value=True)
        with patch.dict("sys.modules", {"tools.cloud_branch_work": SimpleNamespace(verify=verify)}):
            cloud.execute(key, self.root)
        self.assertIn("--machine-type=n2-custom-30-30720", self.command.call_args_list[0].args)
        self.assertEqual((self.root / key / "startup.sh").read_text(), cloud.source(key, self.root))
        verify.assert_called_once_with({"status": "found"})
        self.verify.assert_not_called()
        self.assertEqual(cloud.view(self.root)["state"], "finished")

    def test_change_after_approval_blocks_start(self):
        cloud.action(self.key, "approved", self.root)
        self.work.write_text("print('changed')")
        with self.assertRaises(PermissionError):
            cloud.execute(self.key, self.root)
        self.command.assert_not_called()

    def mock_cloud(self, status="found", described="123"):
        name = cloud.view(self.root)["name"]
        serial = 'boot log\nLAB_RESULT={"status":"' + status + '"}'
        self.command.side_effect = [
            '[{"name":"' + name + '","id":"123"}]',
            serial,
            described,
            "deleted",
        ]

    def test_approved_once_limit_and_verify(self):
        def attempt(_):
            try:
                return cloud.action(self.key, "approved", self.root)["state"]
            except ValueError:
                return "blocked"

        with ThreadPoolExecutor(4) as pool:
            self.assertCountEqual(
                pool.map(attempt, range(4)), ["starting"] + 3 * ["blocked"]
            )
        self.launch.assert_called_once()
        self.mock_cloud()
        cloud.execute(self.key, self.root)
        calls = [call.args for call in self.command.call_args_list]
        self.assertEqual(
            [c[3] for c in calls],
            ["create", "get-serial-port-output", "describe", "delete"],
        )
        for args in calls:
            self.assertIn("--project=test-project", args)
            self.assertIn("--zone=us-central1-a", args)
        for flag in (
            "--no-address",
            "--no-service-account",
            "--no-scopes",
            "--max-run-duration=30m",
            "--instance-termination-action=DELETE",
            "--boot-disk-auto-delete",
            "--boot-disk-size=10GB",
            "--machine-type=n2-highcpu-16",
        ):
            self.assertIn(flag, calls[0])
        self.assertIn(self.work.read_text(), (self.folder / "startup.sh").read_text())
        self.verify.assert_called_once_with({"status": "found"})
        view = cloud.view(self.root)
        self.assertEqual((view["state"], view["cleanup"]), ("finished", "deleted"))
        with self.assertRaises(PermissionError):
            cloud.execute(self.key, self.root)
        cloud.recover_start(self.root)
        self.launch.assert_called_once()

    def test_reused_name_and_failed_verification(self):
        cloud.action(self.key, "approved", self.root)
        self.mock_cloud(described="456")
        self.verify.return_value = False
        cloud.execute(self.key, self.root)
        view = cloud.view(self.root)
        self.assertEqual((view["state"], view["cleanup"]), ("failed", "automatic"))
        self.assertEqual(self.command.call_count, 3)

    def test_ambiguous_failure_no_retry(self):
        cloud.action(self.key, "approved", self.root)
        self.command.side_effect = subprocess.TimeoutExpired("test", timeout=1)
        with self.assertRaises(subprocess.TimeoutExpired):
            cloud.execute(self.key, self.root)
        with self.assertRaises(PermissionError):
            cloud.execute(self.key, self.root)
        self.assertEqual(cloud.view(self.root)["state"], "failed")
        self.assertEqual(self.command.call_count, 1)

    def test_resume_collection_never_recreates(self):
        cloud.action(self.key, "approved", self.root)
        path = self.folder / "job.json"
        cloud.save(
            path,
            dict(
                cloud.read(path),
                state="running",
                started=cloud.time.time(),
                instance_id="123",
                cleanup="automatic",
            ),
        )
        cloud.recover_start(self.root)
        self.assertEqual(self.launch.call_count, 2)
        self.command.side_effect = [
            'LAB_RESULT={"status":"inconclusive"}',
            "123",
            "deleted",
        ]
        cloud.execute(self.key, self.root)
        self.assertEqual(
            self.command.call_args_list[0].args[3], "get-serial-port-output"
        )
        self.assertEqual(cloud.view(self.root)["state"], "inconclusive")
        self.verify.assert_not_called()
