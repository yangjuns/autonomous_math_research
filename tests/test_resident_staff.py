"""Permanent roles and live cloud sessions must remain separate."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cloud_trial
import director_model as relay
import funding
import resident_staff as staff


class ResidentStaffTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.office = self.enterContext(patch.object(relay, "status", return_value=dict(
            state="offline", sessions=[], expires=None)))
        for module, action in ((funding, "action"), (cloud_trial, "action")):
            call = self.enterContext(patch.object(module, action))
            self.addCleanup(call.assert_not_called)
        self.members = staff.members()

    def test_stable_distinct_roles_and_names(self):
        ids = [m["id"] for m in self.members]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, [m["id"] for m in staff.members()])
        self.assertTrue(any("DeepSeek" in m["team"] for m in self.members))
        for m in self.members:
            self.assertIsInstance(m["aliases"], list)
            self.assertTrue(all(m[k].strip() for k in ("id", "name", "department", "role", "duty")))
        names = " ".join(s for m in self.members for s in [m["name"], *m["aliases"]]).casefold()
        for name in ("图灵", "Sam Altman", "Dario Amodei", "Sundar Pichai", "黄仁勋", "Elon Musk"):
            self.assertIn(name.casefold(), names)

    def test_spoken_pichai_alias(self):
        pichai, = [m for m in self.members if "Sundar Pichai" in [m["name"], *m["aliases"]]]
        for alias in ("P 财", "P财", "Sundar Pichai"):
            self.assertIn(alias, pichai["aliases"])

    def test_historical_sessions_do_not_gain_staff_from_subject(self):
        rows = [dict(id="inbox/old-request-001/0", subject="交办方案", department="效率部"),
                dict(id="inbox/old-request-001/1", subject="交办核查", department="验证审计部"),
                dict(id="audit/projection", subject="变量消去 · 独立复查", department="验证审计部")]
        self.office.return_value = dict(state="online", at=100, key="lease",
                                        sessions=[dict(r, start=70, end=80, state="done") for r in rows])
        with patch("sqlite3.connect", side_effect=AssertionError("Unexpected database access")):
            agents = list(relay.agents(self.root, 110))
            roster = staff.report(agents, self.office.return_value)
        self.assertFalse(any(m["pending"] for m in roster["members"]))
        self.assertEqual(len(agents), len(rows))
        self.assertFalse(any(a.get("staff_id") for a in agents))

    def test_unfinished_rows_require_running_state(self):
        rows = [dict(id="topic/"+state, subject="交办方案", department="效率部",
                     start=90, end=None, state=state)
                for state in ("queued", "interrupted", "failed", "running")]
        self.office.return_value = dict(state="online", at=100, key="lease", sessions=rows)
        live = [a for a in relay.agents(self.root, 110) if a["state"] == "running"]
        self.assertEqual(len(live), 1)

    def test_qc_is_live_but_does_not_create_pending_work(self):
        qc = dict(id="resident/next-qc-0123456789abcdef/turing", department="理论研究部",
                  subject="运营核查", state="running", start=90, end=None)
        self.office.return_value = dict(key="office", state="online", at=100, sessions=[qc])
        agents = list(relay.agents(self.root, 110))
        result = staff.report(agents, self.office.return_value)
        active = [m["id"] for m in result["members"] if m["active"]]
        self.assertEqual(active, ["turing"])
        self.assertFalse(any(m["pending"] for m in result["members"]))

    def test_only_live_bound_cloud_sessions_count(self):
        member = self.members[0]
        live = dict(id="a1234567", task="交办方案", staff_id=member["id"],
                    location="cloud_vm", state="running", start=90, end=None)
        agents = [live, dict(live), dict(live, id="local", location="local"),
                  dict(live, id="unknown", staff_id="unassigned"),
                  dict(live, id="waiting", state="queued"),
                  dict(live, id="past", start=20, end=30, state="done")]
        before = deepcopy(agents)
        for state in ("online", "offline", "expired"):
            with self.subTest(state=state):
                result = staff.report(agents, dict(state=state, expires=10**11))
                self.assertNotIn("director", result)
                self.assertEqual(len(result["members"]), len(self.members))
                active = [(m["id"], a["id"], a["task"]) for m in result["members"] for a in m["active"]]
                expected = [(member["id"], live["id"], live["task"])] if state == "online" else []
                self.assertEqual(active, expected)
                self.assertEqual(agents, before)
