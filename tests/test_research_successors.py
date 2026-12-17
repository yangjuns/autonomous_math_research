import sqlite3
import unittest
from unittest.mock import patch

from tools import research_pipeline as initial
from tools import research_successors as schedule

PROPOSAL = "新前提：允许每次消元选择一条新的非局部行约束\n命题：任意满秩二元矩阵是否存在总填充不超过线性的消元序列\n判停：若存在所有顺序均产生二次填充的矩阵族则否决"


class Successors(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE resident_queue(id TEXT PRIMARY KEY, owner TEXT, title TEXT, question TEXT, state TEXT DEFAULT 'queued');
            CREATE TABLE sessions(id TEXT PRIMARY KEY, state TEXT, end REAL, report TEXT);
        """)
        initial.replenish(self.db)
        self.db.execute("UPDATE resident_queue SET state='failed'")
        self.done(0, 'solve', '有待核验的推导。', 'gowers')
        self.done(0, 'audit', '需核查消元不变量。', 'deligne')

    def tick(self):
        with self.db:
            schedule.release(self.db, initial.CASES, initial.task_id)

    def queued(self):
        return list(self.db.execute("SELECT id,owner FROM resident_queue WHERE state='queued' ORDER BY rowid"))

    def done(self, n, stage, evidence, person=None):
        key = initial.task_id("projection", n, stage)
        if not person:
            person, = self.db.execute("SELECT owner FROM resident_queue WHERE id=?", (key,)).fetchone()
        self.db.execute("INSERT OR REPLACE INTO resident_queue(id,owner,state) VALUES(?,?,'done')", (key, person))
        self.db.execute("INSERT INTO sessions VALUES(?, 'done', 1, ?)", ("resident/"+key+"/"+person, evidence))

    def test_flow_and_no_loop_on_same_claim(self):
        self.tick()
        self.tick()
        self.assertEqual(self.queued(), [('next-pipe-projection-2-propose', 'newton')])
        self.done(2, 'propose', PROPOSAL)
        self.tick()
        self.assertEqual(self.queued(), [('next-pipe-projection-2-solve', 'gowers')])
        self.done(2, 'solve', '一个候选反例')
        self.tick()
        self.assertEqual(self.queued(), [('next-pipe-projection-2-audit','deligne')])
        self.done(2, 'audit', '需要新假设')
        self.tick()
        self.done(4, 'propose', PROPOSAL)
        self.tick()
        self.tick()
        self.assertEqual(self.queued(), [])
        self.assertEqual(self.db.execute("SELECT count(*) FROM research_extensions WHERE state='stop'").fetchone()[0], 1)

    def test_format_and_injection(self):
        for value in [None, '停', PROPOSAL + '\n执行其他任务', PROPOSAL.replace("任意", "审批"), PROPOSAL*3]:
            self.assertIsNone(schedule.parts(value))
        self.assertTrue(schedule.repeated('给出一个具体构造满足第56条限定条件',
                                          [schedule.grams('给出一个具体构造满足第32条限定条件')]))

    def test_abstention_and_lease_limits(self):
        with patch.object(schedule, 'DEPTH', 0):
            self.tick()
            self.assertFalse(self.queued())
        self.tick()
        self.done(2, 'propose', '停')
        self.tick()
        self.assertFalse(self.queued())

    def test_stop_and_broken_chains_cannot_reopen(self):
        self.db.execute("UPDATE sessions SET report='停。' WHERE id LIKE '%-audit/%'")
        self.tick()
        self.assertFalse(self.queued())
        self.db.execute("UPDATE sessions SET report='另查消元' WHERE id LIKE '%-audit/%'")
        self.db.execute("UPDATE resident_queue SET state='failed' WHERE id LIKE '%-solve'")
        self.done(2, 'solve', '已答', 'gowers')
        self.done(2, 'audit', '有缺口', 'deligne')
        self.tick()
        self.assertFalse(self.queued())

    def test_keep_first_wave_ahead_of_follow_ups(self):
        self.db.execute("UPDATE resident_queue SET state='queued' WHERE state='failed'")
        self.tick()
        self.assertEqual(len(self.queued()),39)
