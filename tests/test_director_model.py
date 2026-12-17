"""The former cloud office is now a read-only source of historical telemetry."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cloud_office as cloud
import director_model as relay


class ArchivedOfficeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(cloud, "lease", return_value=(
            self.root, {}, dict(key="office", decision="approved", started=1, expires=10**11,
                               state="running", instance_id="1234"))))
        (self.root / "office.json").write_text('"office"')

    def test_no_cloud_transport_or_dispatch(self):
        for module, names in ((cloud, ("startup", "deploy", "request", "pin")),
                              (relay, ("start", "sync", "wake"))):
            for name in names:
                self.assertFalse(hasattr(module, name), name)

    def test_read_only_mirror_staleness_and_retirement(self):
        row = dict(id="topic/a", start=95, end=None, department="效率部",
                   state="running", subject="测试", report="private")
        raw = json.dumps(dict(at=100, sessions=[row])).encode()
        mirror = self.root / "mirror.json"
        mirror.write_bytes(raw)
        agent, = relay.agents(self.root, 110)
        self.assertEqual(agent["location"], "cloud_vm")
        self.assertNotIn("private", str(agent))
        self.assertEqual(list(relay.agents(self.root, 136)), [])
        self.assertEqual(relay.status(self.root, 10**12)["state"], "expired")
        (self.root / "retired-qwen.json").touch()
        self.assertEqual(relay.status(self.root, 110)["state"], "retired")
        self.assertEqual(list(relay.agents(self.root, 110)), [])
        self.assertEqual(mirror.read_bytes(), raw)

    def test_qc_seat_is_a_review_not_research_or_efficiency_floor(self):
        def row(staff, department):
            return dict(id="resident/next-qc-0123456789abcdef/" + staff,
                        department=department, state="running", subject="独立质控", start=1900, end=None)

        live = row("amodei", "验证审计部")
        rows = [live, row("newton", "效率部"), row("turing", "理论研究部"),
                row("unknown-seat", "验证审计部"), row("milnor", "理论研究部"),
                dict(live, id="resident/next-qc-ABCDEF0123456789/amodei"),
                dict(live, id="resident/next-qc-0123456789abcdef/amodei/attempt/1"),
                dict(row("wiles", "验证审计部"), start=700)]
        (self.root / "mirror.json").write_text(json.dumps(dict(at=2000, sessions=rows)))
        agents = list(relay.agents(self.root, 2000))
        self.assertEqual([r["staff_id"] for r in agents], ["amodei", "newton", "turing"])
        self.assertTrue(all(r["qc"] and r["work"] == "review" and r["role"] == "子 Agent"
                            and r["department"] != "效率部" for r in agents))
        self.assertEqual(agents[0]["department"], "验证审计部")
        self.assertIn("独立评测", agents[0]["task"])
        self.assertEqual(list(relay.agents(self.root, 2036)), [])

    def test_completed_qc_remains_on_timeline(self):
        row = dict(id="resident/next-qc-0123456789abcdef/amodei", department="验证审计部",
                   start=90, end=99, state="done", subject="质控", report="private")
        (self.root / "mirror.json").write_text(json.dumps(dict(at=100, sessions=[row])))
        item, = relay.agents(self.root, 500)
        self.assertEqual((item["qc"], item["state"], item["work"]), (True, "done", "review"))
        self.assertNotIn("private", str(item))
