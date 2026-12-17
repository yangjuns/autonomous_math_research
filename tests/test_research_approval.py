"""End-to-end offline dispatch of the hundred-question scope."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import agent_monitor
import funding
from tests.test_parallel_research import success


class ResearchApproval(unittest.TestCase):
    def test_peak_counts_only_overlapping_live_intervals(self):
        tasks = [dict(start=i, end=i+2, state="done") for i in range(4)]
        tasks.append(dict(start=4, end=None, state="running"))
        result = agent_monitor.batch_stats(tasks, dict(questions=list(range(6)), state="running"))
        self.assertEqual((result["peak"], result["running"], result["unsent"]), (2,1,1))

    def test_scale_is_a_separate_one_use_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            root = project / ".lab/funding"
            key = funding.prepare(root, scale=True)
            before = funding.view(root)
            self.assertEqual(before["workers"], 100)
            self.assertEqual(len(set(before["questions"])), 100)
            self.assertEqual(before["files"], ["SCALE_TRIAL.md"])
            self.assertGreaterEqual(before["cap"], 100 * before["reservation"])
            self.assertEqual(before["estimate"], [7_000_000_000, 33_570_000_000])
            summary = agent_monitor.snapshot(project, project)["batch"]
            self.assertEqual((summary["unsent"], summary["running"]), (100, 0))
            with patch.object(funding.subprocess, "Popen") as start:
                funding.action(key, "approved", root)
                with self.assertRaises(ValueError):
                    funding.action(key, "approved", root)
                start.assert_called_once()

            def fake(payload, credential):
                stub = success(payload, credential)
                text = json.loads(payload["messages"][1]["content"])
                if text["question"] == before["questions"][32]:
                    from itertools import combinations
                    edges = list(combinations(range(4), 2)) + list(combinations(range(3, 10), 2))
                    alt = [e for e in edges if e not in [(0, 1), (4, 5)]] + [(0, 4), (1, 5)]
                    stub["choices"][0]["message"]["content"] = json.dumps(
                        dict(result=json.dumps([edges, alt]), argument="test", gap="test")
                    )
                return stub

            with (
                patch.object(funding.Provider, "credential", return_value="offline"),
                patch.object(funding.Provider, "post", side_effect=fake) as post,
                redirect_stdout(io.StringIO()),
            ):
                funding.execute(key, root)
                self.assertEqual(post.call_count, 100)
                with self.assertRaises(PermissionError):
                    funding.execute(key, root)
            after = funding.view(root)
            self.assertEqual(after["state"], "finished")
            self.assertEqual((after["verified"], after["improved"]), (1, 1))
            self.assertEqual(after["held"], 0)
            report = agent_monitor.snapshot(project, project)
            summary = report["batch"]
            self.assertEqual([a["name"] for a in report["agents"]
                              if "严格改进对照值" in a["events"][0][1]], ["Gemini 33"])
            self.assertTrue(all("rating" not in a for a in report["agents"]))
            self.assertEqual((summary["unsent"], summary["running"], summary["completed"]), (0, 0, 100))
