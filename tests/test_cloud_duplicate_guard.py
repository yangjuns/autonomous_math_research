"""Offline checks for VM input reuse. No real approvals, keys or VM calls."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cloud_trial as cloud


class DuplicateGuard(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(cloud, "_command", return_value="test-project"))
        self.launch = self.enterContext(patch.object(cloud, "_launch"))

    def approve_and_close(self, state="finished", automatic=False, **scope):
        key = cloud.prepare(self.root, **scope)
        cloud.action(key, "approved", self.root, automatic=automatic)
        path = self.root / key / "job.json"
        cloud.save(path, dict(cloud.read(path), state=state))
        return key

    def test_reject_history_even_after_a_different_batch(self):
        first = self.approve_and_close(agents=True, automatic=True)
        second = self.approve_and_close("inconclusive", branch=True)
        last = self.approve_and_close("failed")
        with patch.object(cloud, "_agent_script", return_value="changed runner"):
            for scope, key in [({"agents": True}, first), ({"branch": True}, second), ({}, last)]:
                with self.assertRaisesRegex(ValueError, "already approved in " + key[:12]):
                    cloud.prepare(self.root, **scope)
        self.assertEqual(cloud.view(self.root)["key"], last)
        self.assertEqual(len(list(self.root.glob("*/plan.json"))), 3)
        self.assertEqual(self.launch.call_count, 3)

    def test_legacy_families_and_office_are_separate(self):
        base = dict(agents=True, script="COUNT = 10")
        other = dict(base, sessions=20)
        plans = [base, dict(other, script="def _holdout(index, report): pass"),
                 dict(other, stress=True), dict(other, diverse=True), dict(other, overlap=True)]
        seen = set()
        for plan in plans:
            inputs = cloud._input_ids(plan)
            self.assertEqual(len(inputs), plan.get("sessions", 10))
            self.assertFalse(seen & inputs)
            seen.update(inputs)
        self.assertEqual(cloud._input_ids(dict(base, office=True)), set())
        self.assertIn("overlap:16:5", seen)

    def test_new_scope_requires_disjoint_inputs(self):
        self.approve_and_close(agents=True)
        ids = [f"new-family:{i}" for i in range(20)]
        with patch.dict(cloud.AGENT_CONFIG, overlap=False, problem_ids=ids):
            with self.assertRaisesRegex(ValueError, "already approved"):
                cloud.prepare(self.root, agents=True)  # only the IDs changed
        with patch.dict(cloud.AGENT_CONFIG, overlap=False, problem_ids=ids), \
                patch.object(cloud, "_agent_script", return_value="new input generator"):
            ids[0] = "overlap:12:2"
            with self.assertRaisesRegex(ValueError, "already approved"):
                cloud.prepare(self.root, agents=True)
            ids[0] = ids[1]
            with self.assertRaisesRegex(ValueError, "invalid experiment inputs"):
                cloud.prepare(self.root, agents=True)
            ids[0] = "new-family:0"
            self.approve_and_close(agents=True)
        self.assertEqual(self.launch.call_count, 2)

    def test_decline_is_not_a_prior_approval(self):
        key = cloud.prepare(self.root, agents=True)
        cloud.action(key, "declined", self.root)
        self.assertNotEqual(cloud.prepare(self.root, agents=True), key)
        self.launch.assert_not_called()
