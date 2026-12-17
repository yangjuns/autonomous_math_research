import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import monitor


class DashboardTest(unittest.TestCase):
    def test_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "night"
            for name in monitor.STAGES:
                folder = root / name
                folder.mkdir(parents=True)
                (folder / "schedule.json").write_text('{"schedule":[]}')
            tasks = [
                {"id": c * 24, "pair": 1, "mode": mode, "criteria": {}}
                for c, mode in (("a", "team"), ("b", "solo"))
            ]
            (folder / "schedule.json").write_text(json.dumps({"schedule": tasks}))
            case = folder / tasks[0]["id"]
            case.mkdir()
            (case / "start.json").write_text("10")
            review = root / "review"
            review.mkdir()
            for path in (review, case):
                with closing(sqlite3.connect(path / "lab.db")) as db:
                    db.executescript(
                        "CREATE TABLE model_calls(cost INTEGER, bound INTEGER);"
                        "INSERT INTO model_calls VALUES (3,7),(NULL,7);"
                    )
            data = monitor.snapshot(root)
            self.assertEqual((data["state"], data["held"]), ("started", 14))
            self.assertEqual(data["stages"][-1]["done"], 0)
            (case / "grade.json").write_text('{"level":0,"score":"1"}')
            (case / "outcome.json").write_text(
                '{"attempts":[{"http_status":402,"private":"secret"}],"cost":0,"finish":12}'
            )
            (case / "end.json").write_text("12")
            (root / "HALT_HOSTED").touch()
            data = monitor.snapshot(root)
            self.assertEqual((data["state"], data["held"]), ("halt", 7))
            self.assertEqual(data["rows"][0]["http"], 402)
            self.assertEqual(data["stages"][-1]["done"], 1)
            self.assertNotIn("secret", json.dumps(data))

    def test_notes(self):
        self.assertIsNone(monitor.bounds("12"))
        self.assertEqual(
            monitor.bounds(
                r"\frac{41}{8} \le \sup_F \frac{b(F)}{h(F)} \le \frac{21}{2}"
            ),
            ["41/8", "21/2"],
        )

    def test_written_bounds(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "WIDTH_FIVE.md").write_text(
                r"\frac{41}{8} \le \sup_F \frac{b(F)}{h(F)} \le \frac{21}{2}"
            )
            (folder / "WIDTH_LOWER.md").write_text(r"\sup_{h>0} b/h \ge 98/19")
            (folder / "WIDTH_UPPER.md").write_text(r"b \le \frac{251}{25} h")
            self.assertEqual(monitor.research_bounds(folder), ["98/19", "251/25"])
            (folder / "WIDTH_PACKING2.md").write_text(r"\sup_{h>0} b/h\ge276/53")
            (folder / "WIDTH_ROUNDING2.md").write_text(r"b\le \frac{2000000}{200003}h")
            self.assertEqual(monitor.research_bounds(folder), ["276/53", "2000000/200003"])
            (folder / "WIDTH_LOWER.md").write_text(r"\sup_{h>0} b/h \ge 30/1")
            self.assertIsNone(monitor.research_bounds(folder))
