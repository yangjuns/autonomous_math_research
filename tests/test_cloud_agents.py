"""Offline integration with simulated VM creation, model calls and serial data."""
import io
import json
import subprocess
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cloud_trial as cloud
from tools import cloud_agents as worker


class AgentVM(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(tmp) / "plans"
        self.cli = self.enterContext(patch.object(cloud, "_command", return_value="test-project"))
        self.launch = self.enterContext(patch.object(cloud, "_launch"))
        self.key = cloud.prepare(self.root, agents=True)
        self.folder = self.root / self.key

    def test_frozen_scope(self):
        view = cloud.view(self.root)
        self.assertTrue(view["agents"])
        self.assertEqual((view["state"], view["budget_usd"]), ("pending", .60))
        source = cloud.source(self.key, self.root)
        subprocess.run(["bash", "-n"], input=source.encode(), check=True)
        for script in cloud.AGENT_FILES.values():
            self.assertIn(script.read_text(), source)
        self.assertIn("runuser -u nobody", source)
        self.assertIn("timeout -k 10s 26m", source)
        self.assertNotIn("GEMINI_API_KEY", source)
        modified = self.folder / "new.py"
        modified.write_text("pass")
        with patch.dict(cloud.AGENT_FILES, {"vm_overlap.py": modified}):
            self.assertEqual(cloud.view(self.root)["state"], "stale")
            with self.assertRaises(ValueError):
                cloud.action(self.key, "approved", self.root)
        self.launch.assert_not_called()

    def test_all_sessions_and_replay(self):
        def model(port, secret, body):
            msgs = body["messages"]
            action = len(msgs) // 2
            if action:
                self.assertEqual(json.loads(msgs[-1]["content"].split("Last result ")[1].split(" Allowed N")[0])["action"], action-1)
                self.assertNotIn(r'\"action\":0}', body["grammar"])
            return {"choices": [{"message": {"content": json.dumps({"action": action})}}]}

        cloud.action(self.key, "approved", self.root)
        self.launch.assert_called_once()
        name = cloud.view(self.root)["name"]
        log = io.StringIO()

        def cli(*args, **kwargs):
            op = args[3]
            if op == "create":
                self.assertIn("--no-service-account", args)
                self.assertIn("--no-scopes", args)
                self.assertIn("--max-run-duration=30m", args)
                self.assertIn("--instance-termination-action=DELETE", args)
                self.assertIn("--boot-disk-auto-delete", args)
                self.assertIn("--image-project=ubuntu-os-cloud", args)
                self.assertIn("--tags=research-lab-vm-private-ssh", args)
                self.assertEqual((self.folder / "startup.sh").read_text(), cloud.source(self.key, self.root))
                return json.dumps(dict(name=name, id="42"))
            if op == "get-serial-port-output":
                with redirect_stdout(log), patch.object(worker, "request", side_effect=model):
                    result = worker.batch((0, "fake"))
                    worker.emit("LAB_RESULT", result)
                return log.getvalue()
            return {"describe": "42", "delete": "deleted"}[op]

        self.cli.side_effect = cli
        cloud.execute(self.key, self.root)
        self.assertEqual(cloud.view(self.root)["state"], "finished")
        rows = cloud.read(self.folder / "sessions.json")["rows"]
        self.assertEqual(len(rows), 20)
        self.assertTrue(all(row[2] == 2 and row[4] for row in rows))
        result = cloud.read(self.folder / "result.json")
        result["reports"][0]["trials"][0]["observations"][0] = -1
        self.assertFalse(worker.verify(result))

    def test_bad_telemetry_does_not_block_result(self):
        now = time.time()
        cloud._sessions(self.folder, 'LAB_SESSIONS={bad\nLAB_SESSIONS={"at":0,"rows":[]}', now)
        self.assertFalse((self.folder / "sessions.json").exists())

    def test_unavailable_inference_does_not_simulate_work(self):
        with patch.object(worker, "request", side_effect=ConnectionError), redirect_stdout(io.StringIO()):
            result = worker.batch((0, "fake"))
        self.assertEqual(result["status"], "inconclusive")
        self.assertFalse(worker.verify(result))
