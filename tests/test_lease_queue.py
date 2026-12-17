"""Local synthetic jobs only. Workers share a disposable SQLite database."""

import multiprocessing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from tools.lease_queue import Queue


def _leave_unacknowledged_review(path):
    queue = Queue(path, "fixture")
    queue.publish(["source"], 1)
    search = queue.claim("search", 2, 100, 10)
    if not queue.finish(search["token"], dict(id="source", state="candidate"), 101):
        raise AssertionError("candidate not committed")
    if queue.claim("review", 1, 102, 10) is None:
        raise AssertionError("review not leased")
    os._exit(0)  # Model an abrupt worker exit with no SQLite cleanup.


def _consume(path, seat, barrier, output):
    barrier.wait(15)
    queue = Queue(path, "fixture")
    added = queue.publish([str(i) for i in range(48)], 48)
    barrier.wait(15)
    first = queue.claim("search", 0, 10, 100)
    barrier.wait(15)  # All contenders try the same seat before its owner can finish.
    done = []
    item = first or queue.claim("search", seat, 10, 100)
    while item:
        row = dict(id=item["id"], state="exhausted")
        if not queue.finish(item["token"], row, 11):
            raise AssertionError("lost lease")
        done.append(item["id"])
        item = queue.claim("search", seat, 12, 100)
    output.put((added, first is not None, done))


class LeaseQueueTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "queue.sqlite"

    def test_producer_registration_is_permanent_across_clients_and_restarts(self):
        q = Queue(self.path, "fixture")
        other = Queue(self.path, "fixture")
        unrelated = q.acquire("formalize", 0, 100, 30)
        self.assertEqual(other.publish(["legacy"], 10), 1)
        with self.assertRaises(PermissionError):
            other.publish(["wrong-role"], 10, producer=unrelated, now=101)
        producer = q.acquire("propose", 1, 101, 5)
        self.assertEqual(other.publish(["one"], 10, producer=producer, now=102), 1)
        for now, token in ((102, None), (106, producer), (106, None)):
            with self.subTest(now=now, token=token), self.assertRaises(PermissionError):
                other.publish(["blocked"], 10, producer=token, now=now)
        replacement = other.acquire("propose", 1, 106, 5)
        with self.assertRaises(PermissionError):
            q.publish(["stale"], 10, producer=producer, now=107)
        self.assertTrue(q.release(replacement))
        restart = Queue(self.path, "fixture")
        for client in (other, restart):
            with self.assertRaises(PermissionError):
                client.publish(["anonymous"], 10)
            with self.assertRaises(PermissionError):
                client.publish(["released"], 10, producer=replacement, now=107)
        current = restart.acquire("propose", 2, 108, 5)
        self.assertEqual(q.publish(["two"], 10, producer=current, now=109), 1)
        self.assertEqual(restart.snapshot()["published"], ["legacy", "one", "two"])
        self.assertEqual(restart.snapshot()["batches"], 3)

    def test_upgrade_remembers_preexisting_producer_permits_and_candidates(self):
        db = sqlite3.connect(self.path)
        try:
            db.executescript("""
                CREATE TABLE permits(kind TEXT,seat INTEGER,token TEXT UNIQUE,expires REAL,
                                     PRIMARY KEY(kind,seat));
                INSERT INTO permits VALUES('propose',3,'old-token',100);
                CREATE TABLE tasks(pos INTEGER PRIMARY KEY,id TEXT UNIQUE,turn INTEGER,kind TEXT,
                    status TEXT,attempts INTEGER,seat INTEGER,token TEXT UNIQUE,expires REAL,
                    payload TEXT,UNIQUE(kind,seat));
                INSERT INTO tasks VALUES(1,'x',1,'review','ready',0,NULL,NULL,NULL,
                    '{"id":"x","state":"candidate","seat":47}');
            """)
        finally:
            db.close()
        q = Queue(self.path, "fixture")
        self.assertTrue(q.release("old-token"))
        with self.assertRaises(PermissionError):
            q.publish(["anonymous"], 5)
        token = q.claim("review", 1, 101, 5)["token"]
        self.assertFalse(q.finish(token, dict(id="x", state="verified", seat=1), 102))
        self.assertTrue(q.finish(token, dict(id="x", state="verified"), 102))
        self.assertEqual(q.snapshot()["ended"], [dict(id="x", state="verified", seat=47)])

    def test_wrong_stage_or_seat_cannot_renew_or_complete_a_search(self):
        q = Queue(self.path, "fixture")
        q.publish(["x"], 1)
        token = q.claim("search", 1, 100, 5)["token"]
        row = dict(id="x", seat=1, state="search", progress=101)
        self.assertTrue(q.progress(token, row, 101, 5))
        for change in (dict(seat=2), dict(seat=True), dict(search_seat=3), dict(review_seat=1),
                       dict(kind="review"), dict(stage="review"), dict(state="review")):
            with self.subTest(change=change):
                self.assertFalse(q.progress(token, dict(row, **change), 103, 100))
                self.assertFalse(q.finish(token, dict(dict(row, state="candidate"), **change), 103))
        self.assertEqual(q.snapshot()["active"], [row])
        self.assertEqual(q.recover(106), 1)
        self.assertEqual(q.snapshot()["reviewing"], 0)

    def test_review_seat_is_independent_and_preserves_original_search_identity(self):
        q = Queue(self.path, "fixture")
        q.publish(["x"], 1)
        search = q.claim("search", 119, 100, 5)
        candidate = dict(id="x", state="candidate", seat=119)
        self.assertTrue(q.finish(search["token"], candidate, 101))
        token = q.claim("review", 2, 102, 5)["token"]
        progress = dict(candidate, state="review", review_seat=2)
        final = dict(progress, state="verified")
        for change in (dict(seat=2), dict(search_seat=2), dict(review_seat=3),
                       dict(review_seat=2.0), dict(kind="search"), dict(stage="search")):
            with self.subTest(change=change):
                self.assertFalse(q.progress(token, dict(progress, **change), 103, 30))
                self.assertFalse(q.finish(token, dict(final, **change), 103))
        self.assertFalse(q.progress(token, dict(progress, state="search"), 103, 30))
        self.assertEqual(q.snapshot()["ended"], [candidate])
        self.assertFalse(q.finish(token, final, 107))
        self.assertEqual(q.recover(107), 1)
        new = Queue(self.path, "fixture").claim("review", 3, 108, 5)
        self.assertFalse(q.progress(token, progress, 109, 30))
        self.assertFalse(q.finish(token, final, 109))
        self.assertFalse(q.finish(new["token"], final, 109))
        self.assertTrue(q.progress(new["token"], dict(progress, review_seat=3), 109, 10))
        self.assertTrue(q.finish(new["token"], dict(id="x", state="verified", review_seat=3), 114))
        self.assertEqual(q.snapshot()["ended"], [dict(final, review_seat=3)])

    def test_review_cannot_invent_a_seat_for_a_compact_candidate(self):
        q = Queue(self.path, "fixture")
        q.publish(["x"], 1)
        token = q.claim("search", 9, 0, 5)["token"]
        self.assertTrue(q.finish(token, dict(id="x", state="candidate"), 1))
        review = Queue(self.path, "fixture").claim("review", 2, 2, 5)
        self.assertFalse(q.finish(review["token"], dict(id="x", state="rejected", seat=2), 3))
        self.assertTrue(q.finish(review["token"], dict(id="x", state="rejected", seat=9), 3))

    def test_concurrent_publish_and_claim(self):
        ctx = multiprocessing.get_context("spawn")
        barrier, output = ctx.Barrier(4), ctx.Queue()
        self.addCleanup(output.close)
        workers = [ctx.Process(target=_consume, args=(self.path, i, barrier, output))
                   for i in range(1, 5)]
        try:
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(20)
                self.assertEqual(worker.exitcode, 0)
            results = [output.get(timeout=3) for _ in workers]
        finally:
            for worker in workers:
                if worker.is_alive():
                    worker.terminate()
                    worker.join()
        self.assertEqual(sum(r[0] for r in results), 48)
        self.assertEqual(sum(r[1] for r in results), 1)
        snapshot = Queue(self.path, "fixture").snapshot()
        expected = [str(i) for i in range(48)]
        self.assertEqual(snapshot["published"], expected)
        self.assertEqual(snapshot["batches"], 1)
        self.assertCountEqual([ident for _, _, batch in results for ident in batch], expected)
        self.assertEqual([r["id"] for r in snapshot["ended"]], expected)
        self.assertEqual((snapshot["busy"], snapshot["ready"]), (0, 0))

    def test_ready_limit_fifo_progress_restart_and_fences(self):
        q = Queue(self.path, "fixture")
        self.assertEqual(q.publish(["b", "b", "a", "c"], 2), 2)
        first = q.claim("search", 0, 100, 5)
        self.assertEqual((first["id"], first["attempts"], first["row"]), ("b", 1, None))
        self.assertEqual(q.publish(["b", "a", "c", "d"], 2), 1)
        self.assertIsNone(q.claim("search", 0, 101, 5))
        self.assertEqual(q.snapshot(), dict(published=["b", "a", "c"], active=[], ended=[],
                                           ready=2, busy=1, reviewing=0, dead=0, retries=0, batches=2))
        token = first["token"]
        row = dict(id="b", state="search", steps=1, progress=103)
        self.assertFalse(q.progress(token, dict(row, id="a"), 103, 50))
        self.assertTrue(q.progress(token, row, 103, 5))
        restart = Queue(self.path, "fixture")
        self.assertEqual(restart.snapshot()["active"], [row])
        self.assertEqual(restart.recover(105), 0)
        done = dict(id="b", state="exhausted")
        for bad in (dict(done, id="a"), dict(done, run="wrong"), dict(done, state="verified")):
            self.assertFalse(q.finish(token, bad, 106))
        self.assertFalse(q.progress(token, row, 108, 5))
        self.assertFalse(q.finish(token, done, 108))
        self.assertEqual(restart.recover(108), 1)
        self.assertEqual(q.recover(108), 0)
        self.assertEqual(q.snapshot()["active"], [])
        self.assertEqual([q.claim("search", seat, 109, 5)["id"] for seat in (1, 2)], ["a", "c"])
        replacement = q.claim("search", 0, 109, 5)
        self.assertEqual((replacement["id"], replacement["attempts"]), ("b", 2))
        self.assertNotEqual(token, replacement["token"])
        self.assertFalse(q.finish(token, done, 110))
        self.assertFalse(q.progress(token, row, 110, 5))
        self.assertTrue(restart.finish(replacement["token"], done, 110))
        self.assertFalse(q.finish(replacement["token"], done, 110))
        self.assertEqual(q.snapshot()["ended"], [done])
        with self.assertRaises(ValueError):
            Queue(self.path, "different")

    def test_review_handoff_is_atomic_and_replaces_candidate_once(self):
        q = Queue(self.path, "fixture")
        q.publish(["x", "y"], 2)
        search = q.claim("search", 0, 0, 5)
        candidate = dict(id="x", state="candidate", proof="synthetic")
        self.assertTrue(q.finish(search["token"], candidate, 1))
        self.assertFalse(q.finish(search["token"], candidate, 1))
        self.assertTrue(q.claim("search", 0, 2, 5))
        review = Queue(self.path, "fixture").claim("review", 0, 2, 5)
        self.assertEqual((review["row"], review["attempts"]), (candidate, 1))
        self.assertIsNone(q.claim("review", 1, 2, 5))
        self.assertTrue(q.progress(review["token"], dict(id="x", state="review"), 6, 5))
        self.assertEqual(q.snapshot()["ended"], [candidate])
        self.assertEqual(q.snapshot()["reviewing"], 1)
        self.assertFalse(q.finish(review["token"], candidate, 8))
        final = dict(candidate, state="verified")
        self.assertTrue(q.finish(review["token"], final, 8))
        self.assertFalse(q.finish(review["token"], dict(final, state="rejected"), 9))
        self.assertEqual(q.snapshot()["ended"], [final])
        self.assertEqual(q.snapshot()["reviewing"], 0)
        self.assertEqual(q.publish(["x", "y"], 10), 0)
        self.assertEqual(q.snapshot()["batches"], 1)

    def test_restart_after_worker_loss_recovers_only_the_expired_review(self):
        worker = multiprocessing.get_context("spawn").Process(
            target=_leave_unacknowledged_review, args=(self.path,))
        worker.start()
        worker.join(15)
        if worker.is_alive():
            worker.terminate()
            worker.join()
        self.assertEqual(worker.exitcode, 0)
        q = Queue(self.path, "fixture")
        self.assertEqual(q.recover(111), 0)
        self.assertIsNone(q.claim("review", 0, 111, 10))
        self.assertEqual(q.recover(112), 1)
        item = q.claim("review", 0, 112, 10)
        self.assertEqual((item["attempts"], item["row"]), (2, dict(id="source", state="candidate")))
        rejected = dict(id="source", state="rejected")
        self.assertTrue(q.finish(item["token"], rejected, 113))
        self.assertEqual(q.recover(200), 0)
        self.assertEqual(q.snapshot()["ended"], [rejected])

    def test_retry_limit_per_stage_and_dead_review_preserves_candidate(self):
        q = Queue(self.path, "fixture")
        q.publish(["x", "y"], 2)
        for attempt in range(1, 4):
            x, y = [q.claim("search", i, attempt, 1) for i in range(2)]
            self.assertEqual((x["attempts"], y["attempts"]), (attempt, attempt))
            if attempt == 3:
                candidate = dict(id="x", state="candidate")
                self.assertTrue(q.finish(x["token"], candidate, 3.5))
            self.assertEqual(q.recover(attempt + 1), 2 if attempt < 3 else 1)
        self.assertEqual(q.snapshot()["dead"], 1)
        self.assertIsNone(q.claim("search", 1, 5, 10))
        for attempt in range(1, 4):
            review = q.claim("review", 0, 5 + attempt, 1)
            self.assertEqual((review["attempts"], review["row"]), (attempt, candidate))
            self.assertEqual(q.recover(6 + attempt), 1)
        self.assertIsNone(q.claim("review", 1, 10, 10))
        self.assertFalse(q.finish(review["token"], dict(candidate, state="verified"), 10))
        self.assertEqual(Queue(self.path, "fixture").snapshot(),
                         dict(published=["x", "y"], active=[], ended=[candidate], ready=0,
                              busy=0, reviewing=0, dead=2, retries=6, batches=1))


class CapacityTests(unittest.TestCase):
    def test_fenced_producer_roles_and_worker_capacity(self):
        with tempfile.TemporaryDirectory() as temp:
            queue = Queue(Path(temp)/"test.db", "example")
            first = queue.acquire("propose", 29, 100, 5)
            self.assertIsNone(queue.acquire("propose", 29, 104, 5))
            replacement = queue.acquire("propose", 29, 105, 5)
            self.assertFalse(queue.release(first))
            with self.assertRaises(PermissionError):
                queue.publish(["candidate"], 1, producer=first, now=105)
            self.assertEqual(queue.publish(["candidate"], 1, producer=replacement, now=105), 1)
            with self.assertRaises(ValueError):
                queue.acquire("propose", 30, 105, 5)
            for kind, limit in (("search",120),("review",30)):
                with self.assertRaises(ValueError):
                    queue.claim(kind, limit, 105, 5)
            worker = queue.claim("search",119,105,5)
            self.assertTrue(queue.finish(worker["token"],dict(id="candidate",state="candidate"),106))
            self.assertEqual(queue.claim("review",29,106,5)["id"],"candidate")

    def test_api_permits_are_shared_not_per_client(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"test.db"
            first = Queue(path, "example")
            second = Queue(path, "example")
            tokens = {first.acquire("api",slot,100,60) for slot in range(10_000)}
            self.assertEqual(len(tokens),10_000)
            self.assertNotIn(None,tokens)
            self.assertIsNone(second.acquire("api",9999,110,60))
            with self.assertRaises(ValueError):
                second.acquire("api",10000,110,60)
            self.assertTrue(second.release(tokens.pop()))
