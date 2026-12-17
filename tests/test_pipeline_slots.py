from concurrent.futures import Future
import sqlite3
from unittest import TestCase
from unittest.mock import Mock

from tools.resident_research import fill


class FreeSlots(TestCase):
    def test_slow_first_job_cannot_block_a_new_direction(self):
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE resident_queue(id TEXT PRIMARY KEY, owner TEXT, state TEXT)")
        db.executemany("INSERT INTO resident_queue VALUES(?,?,'queued')", [
            ("next-a", "one"), ("next-b", "two"), ("next-c", "two"), ("next-d", "three")])
        slow, fast = Future(), Future()
        jobs = {slow: ("one",), fast: ("two",)}
        fast.set_result(None)
        busy = {}
        pool = Mock()
        pool.submit.side_effect = lambda *args: Future()
        def tick():
            fill(db, pool, jobs, busy, dict.fromkeys(("one","two","three")), None, slots=2)
        tick()
        self.assertEqual(list(busy), ["two"])
        self.assertFalse(slow.done())
        tick()
        self.assertEqual(pool.submit.call_count, 1)
        slow.set_exception(RuntimeError())
        tick()
        self.assertEqual(set(busy), {"one","two"})
        busy["one"].set_result(None)
        tick()
        self.assertEqual(set(busy), {"three","two"})
        self.assertEqual(db.execute("SELECT id FROM resident_queue WHERE state='queued'").fetchone()[0],
                         "next-c")

    def test_resume_preserves_deliveries_and_never_replays_an_attempt(self):
        from tools.resident_research import resume_queue
        with sqlite3.connect(':memory:', isolation_level=None) as db:
            self.addCleanup(db.close)
            db.executescript("""
                CREATE TABLE sessions(id TEXT PRIMARY KEY, state TEXT, end REAL, report TEXT);
                CREATE TABLE resident_queue(id TEXT PRIMARY KEY, owner TEXT, state TEXT);
                INSERT INTO resident_queue VALUES('next-a','one','queued'),('next-b','one','running'),
                    ('next-c','one','running'),('next-d','one','queued'),('next-e','one','done'),
                    ('next-f','one','running');
            """)
            with self.assertRaises(RuntimeError):
                resume_queue(db)
            db.executescript("""
                INSERT INTO sessions VALUES('inbox/1','running',NULL,''),
                    ('resident/next-b/one','done',45,'report'),
                    ('resident/next-c/one','running',NULL,''),
                    ('resident/next-d/one','failed',12,'');
            """)
            for _ in range(2):
                resume_queue(db)
                self.assertEqual([r[0] for r in db.execute("SELECT state FROM resident_queue ORDER BY id")],
                                 ['queued','done','failed','failed','done','failed'])
                self.assertEqual(db.execute("SELECT state FROM sessions WHERE id='inbox/1'").fetchone()[0],
                                 'running')
                self.assertEqual(db.execute("SELECT state FROM sessions WHERE id='resident/next-c/one'").fetchone()[0],
                                 'interrupted')
