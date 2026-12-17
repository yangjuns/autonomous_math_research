"""In-memory VM queue and synthetic receipts. No model, service or network."""
import sqlite3
import unittest
from unittest.mock import Mock

import resident_staff
from tools import office_quality as qc, resident_research


class OfficeQualityTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE resident_posts(id TEXT PRIMARY KEY, department TEXT);
            CREATE TABLE resident_queue(id TEXT PRIMARY KEY, owner REFERENCES resident_posts(id),
                                        title TEXT, question TEXT, state TEXT DEFAULT 'queued');
            CREATE TABLE sessions(id TEXT PRIMARY KEY, state TEXT, start REAL, end REAL, report TEXT);
            CREATE TABLE inbox(id TEXT PRIMARY KEY, kind TEXT, state TEXT, created REAL, body TEXT);
        """)
        self.staff = {key: dept for key, _, _, dept, *_ in resident_staff.CORE if dept == "验证审计部"}
        self.db.executemany("INSERT INTO resident_posts VALUES(?,?)", self.staff.items())

    def refill(self, now=10000):
        return qc.refill(self.db, 20000, now)

    def rows(self, state="queued"):
        return self.db.execute("SELECT * FROM resident_queue WHERE state=? ORDER BY rowid", (state,)).fetchall()

    def finish(self, row, *, owner=None, state="done", report="审核意见", start=9000, end=9100):
        self.db.execute("UPDATE resident_queue SET state='done' WHERE id=?", (row["id"],))
        ident = f"resident/{row['id']}/{owner or row['owner']}"
        self.db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (ident, state, start, end, report))

    def finish_round(self):
        for index, row in enumerate(self.rows()):
            self.finish(row, report=f"独立记录-{index}-结束")

    def test_real_seats_accepted_by_existing_dispatcher_without_duplicate_replenishment(self):
        self.assertEqual(self.refill(), 10)
        rows = self.rows()
        self.assertEqual(len(set(qc.POSTS)), 10)
        self.assertEqual({r["owner"] for r in rows}, set(qc.POSTS))
        self.assertEqual(len({r["question"] for r in rows}), 10)
        for row in rows:
            self.assertRegex(row["id"], "^next-qc-[a-f0-9]{16}$")
            self.assertTrue(row["question"].startswith(qc.SCOPE))
        self.assertEqual(self.refill(), 0)
        pool, busy = Mock(), {}
        resident_research.fill(self.db, pool, {}, busy, self.staff, Mock())
        self.assertEqual(set(busy), set(qc.POSTS))
        self.assertEqual(pool.submit.call_count, 10)
        self.assertEqual(len(self.rows("running")), 10)
        self.assertEqual(self.refill(), 0)
        self.assertFalse(self.db.execute("SELECT 1 FROM sessions").fetchone())

    def test_unconfirmed_role_fails_closed(self):
        self.db.execute("UPDATE resident_posts SET department='other' WHERE id=?", (qc.POSTS[-1],))
        with self.assertRaises(ValueError):
            self.refill()
        self.assertFalse(self.rows())

    def test_each_check_binds_one_author_and_ends_after_second_round(self):
        self.refill()
        originals = self.rows()
        self.finish_round()
        self.assertEqual(self.refill(), 10)
        for i, (parent, review) in enumerate(zip(originals, self.rows(), strict=True)):
            self.assertNotEqual(parent["owner"], review["owner"])
            self.assertIn(parent["question"], review["question"])
            self.assertIn(f"独立记录-{i}-结束", review["question"])
            self.assertEqual(review["question"].count("独立记录-"), 1)
        self.finish_round()
        for now in (10000, 10500, 17599):
            self.assertEqual(self.refill(now), 0)
        self.assertEqual(len(self.rows("done")), 20)

    def test_wrong_owner_failed_unfinished_or_changed_record_never_unlocks_review(self):
        self.refill()
        rows = self.rows()
        self.finish(rows[0], owner=rows[1]["owner"])
        self.finish(rows[1], state="failed")
        self.finish(rows[2], report=" ")
        self.finish(rows[3], end=None)
        self.finish(rows[4], end=10001)
        self.finish(rows[5], end=8999)
        self.finish(rows[6])
        self.db.execute("UPDATE resident_queue SET question='changed' WHERE id=?", (rows[6]["id"],))
        self.finish(rows[7])
        self.db.execute("UPDATE resident_queue SET state='failed' WHERE id=?", (rows[7]["id"],))
        self.db.execute("UPDATE resident_queue SET state='done' WHERE id=?", (rows[8]["id"],))
        self.finish(rows[9], report="唯一有效意见")
        self.assertEqual(self.refill(), 1)
        review, = self.rows()
        self.assertIn("唯一有效意见", review["question"])
        self.assertNotEqual(review["owner"], rows[9]["owner"])

    def test_preexisting_receipt_prevents_reissue_without_queue_row(self):
        self.refill()
        original = self.rows()[0]
        self.finish(original, state="interrupted")
        self.db.execute("DELETE FROM resident_queue WHERE id=?", (original["id"],))
        self.assertEqual(self.refill(), 0)
        self.assertEqual(len(self.rows()), 9)

    def test_existing_work_and_expiry_preempt_quality_dispatch(self):
        self.db.execute("INSERT INTO resident_queue(id,owner) VALUES('next-pipe-existing',?)", (qc.POSTS[0],))
        for state in ("queued", "running"):
            self.db.execute("UPDATE resident_queue SET state=?", (state,))
            self.assertEqual(self.refill(), 0)
        self.db.execute("UPDATE resident_queue SET state='done'")
        self.assertEqual(self.refill(17600), 0)
        self.assertEqual(self.refill(20000), 0)
        self.assertEqual(self.refill(17599), 10)
        self.finish_round()
        self.assertEqual(self.refill(17600), 0)

    def event(self, n, wait):
        key = f"private-{n}"
        self.db.execute("INSERT INTO inbox VALUES(?,'task','analyzed',?,'private body')", (key, n))
        for stage in ("plan", "reply"):
            self.db.execute("INSERT INTO sessions VALUES(?,'done',?,?,'private answer')",
                            (f"inbox/{key}/{stage}", n+wait, n+wait+10))

    def test_only_new_complete_incident_groups_trigger_with_no_text_forwarding(self):
        self.refill()
        self.finish_round()
        self.refill()
        self.finish_round()
        for i in range(10):
            self.event(i, 300)
        self.assertEqual(self.refill(), 0)
        for i in range(10, 19):
            self.event(i, 301)
        self.assertEqual(self.refill(), 0)
        self.event(19, 400)
        self.assertEqual(self.refill(), 1)
        incident, = self.rows()
        self.assertIn("400", incident["question"])
        self.assertNotIn("private", incident["question"])
        self.assertEqual(self.refill(), 0)
        self.finish(incident)
        self.assertEqual(self.refill(), 1)
        self.finish_round()
        self.assertEqual(self.refill(11000), 0)
        for i in range(20, 30):
            self.event(i, 700)
        self.assertEqual(self.refill(), 1)
        new, = self.rows()
        self.assertNotEqual(incident["id"], new["id"])
        self.assertIn("700", new["question"])
