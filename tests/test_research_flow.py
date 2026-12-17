import json
import sqlite3
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab import shift
from tools import lean_pool, research_flow, research_pools


class Flow(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", root))

    def database(self, module):
        path = module.home()
        path.mkdir()
        db = sqlite3.connect(path / "lab.db", isolation_level=None)
        self.addCleanup(db.close)
        db.executescript(module.SCHEMA)
        return db

    def test_missing_is_unknown(self):
        data = research_flow.snapshot()
        self.assertTrue(all(n is None for n in data["stages"].values()))
        self.assertEqual(data["events"], [])

    def test_queue_roles_only_real_handoffs(self):
        db = self.database(research_pools)
        self.database(lean_pool)
        now = time.time() - 20
        for stage in ("review", "screen", "research"):
            db.execute(
                """INSERT INTO pool_jobs(uid,seed,depth,stage,state,step,changed)
                VALUES(?, 'secret',4,?,'busy',2,?)""",
                (stage, stage, now),
            )
        for stage in ("review", "research"):
            for number in (1, 2):
                db.execute(
                    "INSERT INTO pool_calls VALUES(?,?,?,?,?)",
                    (stage, "research" + str(number), "private", "raw", now),
                )
        data = research_flow.snapshot()
        self.assertEqual(
            data["events"], [{"stage": "research", "outcome": "done", "at": now}]
        )
        for stage in ("review", "screen", "research"):
            self.assertEqual(data["stages"][stage], 1)
        self.assertNotRegex(json.dumps(data), "private|raw|secret")
        db.execute(
            "UPDATE pool_jobs SET state='failed',reason='retired_unsettled_usage' WHERE stage='research'"
        )
        self.assertEqual(research_flow.snapshot()["retained"], 1)

    def test_cloud_queue_is_not_active(self):
        db = self.database(lean_pool)
        db.execute(
            """INSERT INTO lean_jobs(uid,original,stage,state,changed)
                  VALUES('secret', 'private', 'cloud','waiting',?)""",
            (time.time(),),
        )
        with patch.object(research_flow, "_cloud", return_value=0):
            self.assertEqual(research_flow.snapshot()["stages"]["cloud"], 0)
        with patch.object(research_flow, "_cloud", side_effect=ValueError):
            self.assertIsNone(research_flow.snapshot()["stages"]["cloud"])
        db.execute("UPDATE lean_jobs SET stage='audit',state='verified'")
        self.assertEqual(research_flow.snapshot()["events"][0]["stage"], "knowledge")

    def test_index_counts_exclude_unauthenticated_flags(self):
        db = self.database(lean_pool)
        db.execute(
            """INSERT INTO lean_jobs(uid,original,stage,state,changed)
                  VALUES('unverified', 'private', 'audit','verified',?)""",
            (time.time(),),
        )
        data = research_flow.dashboard()
        self.assertEqual(data["lean"]["totals"]["verified"], 0)
        self.assertFalse(data["flow"]["events"])
