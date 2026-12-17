import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import agent_monitor as monitor


class MonitorHistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with closing(sqlite3.connect(self.root / "state_5.sqlite")) as db:
            db.executescript("""
                CREATE TABLE threads(id,name,agent_nickname,agent_path,model,thread_source,
                    updated_at,cwd,archived);
                CREATE TABLE thread_spawn_edges(child_thread_id,parent_thread_id);
            """)
            db.execute("""INSERT INTO threads VALUES
                ('worker',NULL,NULL,'/root/engineering','model','subagent',900,?,0)""",
                (str(self.root),))
            db.commit()
        with closing(sqlite3.connect(self.root / "thread_history_1.sqlite")) as db:
            db.executescript("""
                CREATE TABLE thread_items(thread_id,turn_id,rollout_ordinal,item_type,created_at_ms,item_json);
                CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status,started_at,completed_at);
                CREATE UNIQUE INDEX turn_order ON thread_turns(thread_id,rollout_ordinal);
            """)
            db.executemany("INSERT INTO thread_turns VALUES('worker',?,?,?,?,?)",
                           [(str(i), i, "failed" if i == 98 else "completed", i, i + 1)
                            for i in reversed(range(100))])
            db.commit()

    def test_only_latest_turn_is_reported_without_scoring(self):
        agent, = monitor.codex_agents(self.root, self.root, 1000)
        self.assertEqual((agent["start"], agent["end"]), (99, 100))
        self.assertNotIn("review_key", agent)
        self.assertNotIn("rating", agent)
