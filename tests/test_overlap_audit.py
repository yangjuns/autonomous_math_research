import json
import unittest

from tools import overlap_audit, vm_overlap


class OverlapAudit(unittest.TestCase):
    def test_counts_and_independent_replay(self):
        def simulate(i):
            actions = iter([i % 12, (i + 7) % 12])
            return vm_overlap.run_agent(i, lambda _: json.dumps({"action": next(actions)}))
        data = dict(status="found", reports=[simulate(i) for i in range(20)])
        stats = overlap_audit.check(data)
        self.assertEqual(stats["layouts"], 40)
        self.assertEqual(sum(stats[k] for k in ("improved", "decreased", "tied")), 20)
        data["reports"][19]["trials"][0]["observations"][3] += 1
        with self.assertRaisesRegex(ValueError, "group 19"):
            overlap_audit.check(data)

    def test_feed_distinguishes_pending_and_verified_experiments(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from research_updates import cloud_updates

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / 'example'
            folder.mkdir()
            plan = dict(agents=True, overlap=True, sessions=2, summary="四段计数")
            (folder / 'plan.json').write_text(json.dumps(plan))
            job = dict(decision="approved", key=folder.name, instance_id="vm",
                       state="running", started=100)
            path = folder / 'job.json'
            path.write_text(json.dumps(job))
            self.assertEqual(next(cloud_updates(root))["kind"], "云端实验")
            path.write_text(json.dumps(dict(job, state="finished", ended=200, status="found")))
            one = dict(trials=[dict(covered=5), dict(covered=7)])
            two = dict(trials=[dict(covered=7), dict(covered=4)])
            results = folder / "result.json"
            results.write_text(json.dumps(dict(reports=[one])))
            self.assertEqual(list(cloud_updates(root)), [])
            results.write_text(json.dumps(dict(reports=[one, two])))
            item, = cloud_updates(root)
            self.assertEqual(item["kind"], "实验复核")
            self.assertIn("4 个布局", item["title"])
            self.assertIn("1 组第二次覆盖数更高", item["text"])
