"""Real scheduler and ledger in a private temporary directory. No network."""

import fcntl
import sqlite3
import time
import unittest
from contextlib import closing
from unittest.mock import patch

import funding
from lab.store import encode
from tests import test_pool_billing as fixture
from tools import pool_retire as retire
from tools import research_pools as pools


class Retirement(unittest.TestCase):
    setUp = fixture.PoolBilling.setUp
    activate = fixture.PoolBilling.activate
    answer = fixture.PoolBilling.answer

    def prepare(self, reason="invalid_prompt", *, review=False):
        def transport(body, secret, folder, op, **kwargs):
            path = folder / "timing" / op
            path.parent.mkdir(exist_ok=True)
            trace = {
                "at": time.time(),
                "ms": 0,
                "sent_ms": 0,
                "headers_ms": 0,
                "status": 200,
            }
            if not replies:
                result = {"error": "unverified response"}
                if reason == "invalid_prompt":
                    result.update(error_code=reason)
                    trace.update(
                        state="error",
                        terminal="error",
                        reason="provider",
                        prompt_refusal=1,
                        error_code=reason,
                    )
                else:
                    trace.update(
                        state="connection_or_protocol_error",
                        terminal="response.incomplete",
                        reason="usage",
                        incomplete_reason=reason,
                    )
                self.trace = path
                response = result, None, True
            else:
                self.answer(replies.pop(0))
                trace.update(state="response.completed", terminal="response.completed")
                response = self.send.return_value
            funding.save(path, dict(trace, trace=[[0, trace["state"]]]))
            return response

        replies = [fixture.DESIGN, fixture.SCREEN]
        if review:
            replies.append(fixture.DRAFT)
        turns = len(replies) + 1
        self.send.side_effect = transport
        root = pools.home()
        with (
            pools.exclusive(root),
            patch.object(
                fixture.pool_topics,
                "seed",
                side_effect=lambda i, *a, **kw: fixture.SEED if i == 0 else None,
            ),
            patch.object(fixture.pool_topics, "_historical", return_value=set()),
        ):
            server = pools.Scheduler(root, fixture.ctl, fixture.pool_topics)
            try:
                for _ in range(turns):
                    server.tick()
                    for future in server.pending:
                        future.result(timeout=4)
                server.harvest()
                self.job = dict(server.sql("SELECT * FROM pool_jobs").fetchone())
                self.assertEqual(self.job["state"], "held")
            finally:
                server.close()
        self.uid = self.job["uid"]
        self.invoice = self.lab / "funding" / self.job["grant_key"]
        self.marker = self.lab / "funding" / "retired-studies" / self.job["grant_key"]
        self.queue = root / "lab.db"
        self.ledger = self.invoice / "trial/lab.db"
        self.assertEqual(self.send.call_count, turns)

    def inspect(self):
        with closing(sqlite3.connect(self.queue)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM pool_jobs").fetchone()
            ledger = fixture.ctl._Reader(self.ledger.parent)
            with closing(ledger.db):
                return retire._inspect(
                    db,
                    row,
                    ledger,
                    funding.read(self.invoice / "plan.json"),
                    time.time(),
                )

    def test_retirement_preserves_full_reservation(self):
        self.prepare()
        evidence = self.inspect()
        self.assertEqual(list(retire.preview()), [evidence])
        self.assertFalse(self.marker.exists())
        with closing(sqlite3.connect(self.ledger)) as db:
            before = list(db.iterdump())
            self.assertEqual(
                retire.retire(self.uid, evidence["confirmation"]), evidence
            )
            self.assertEqual(list(db.iterdump()), before)
        self.assertEqual(evidence["retained_nusd"], fixture.ctl.RATE.bound)
        self.assertEqual(evidence["spent_nusd"], 16000)
        self.assertFalse(evidence["allow_resume"])
        self.assertEqual(funding.read(self.marker)["evidence"], evidence)
        self.assertFalse(list(retire.preview()))
        self.assertEqual(pools.snapshot()["totals"]["failed"], 1)
        with self.assertRaises(PermissionError):
            retire.retire(self.uid, evidence["confirmation"])
        self.assertEqual(self.send.call_count, 3)

    def test_transport_requires_acknowledged_delivery_and_exact_stream_loss(self):
        trace = dict(status=200, state="connection_or_protocol_error", reason="eof",
                     sent_ms=10, headers_ms=20, last_event_ms=30, last_byte_ms=40, ms=41,
                     **{"response.created": 21, "response.in_progress": 22},
                     trace=[[0, "connecting"], [10, "sent"], [20, "headers"],
                            [21, "response.created"], [22, "response.in_progress"],
                            [41, "connection_or_protocol_error"]])
        result = {"error": "transport"}
        self.assertEqual(retire._stream_loss(result, trace), "stream_lost")
        for change in (dict(usage={}), dict(reason="timeout"), dict(status=500),
                       dict(terminal="response.completed"), dict(trace=trace["trace"][:-2]),
                       dict(last_event_ms=7), dict(error_code="other")):
            with self.assertRaises(PermissionError):
                retire._stream_loss(result, dict(trace, **change))
        with self.assertRaises(PermissionError):
            retire._stream_loss({"error": "unknown"}, trace)

    def test_terminal_review_refusal_preserves_draft_and_reservation(self):
        self.prepare(review=True)
        evidence = self.inspect()
        self.assertEqual(evidence["spent_nusd"], 24000)
        self.assertEqual(evidence["retained_nusd"], fixture.ctl.RATE.bound)
        self.assertFalse(evidence["allow_resume"])
        self.assertEqual(retire.retire(self.uid, evidence["confirmation"]), evidence)
        self.assertEqual(self.send.call_count, 4)
        self.assertEqual(pools.snapshot()["totals"]["accepted"], 0)
        with closing(sqlite3.connect(self.queue)) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM pool_calls").fetchone()[0], 3
            )

    def test_review_rejects_changed_draft(self):
        self.prepare(review=True)
        with closing(sqlite3.connect(self.queue)) as db, db:
            db.execute(
                "UPDATE pool_jobs SET previous=?", (encode(fixture.UNKNOWN).decode(),)
            )
        self.assertEqual(
            list(retire.preview()), [{"uid": self.uid, "state": "blocked"}]
        )

    def test_review_without_terminal_refusal_stays_held(self):
        self.prepare("max_output_tokens", review=True)
        self.assertEqual(
            list(retire.preview()), [{"uid": self.uid, "state": "blocked"}]
        )

    def test_incomplete_with_matching_marker_survives_interruption(self):
        self.prepare("max_output_tokens")
        evidence = self.inspect()
        self.assertEqual(evidence["reason"], "unverified_usage")
        self.marker.parent.mkdir()
        funding.save(
            self.marker,
            {"decision": "retire_pool", "evidence": evidence, "at": time.time()},
        )
        self.assertEqual(retire.retire(self.uid, evidence["confirmation"]), evidence)
        self.assertEqual(self.send.call_count, 3)

    def test_never_retire_unrecognized_or_changed_failure(self):
        self.prepare()
        evidence = self.inspect()
        with self.assertRaises(PermissionError):
            retire.retire(self.uid, "f" * 64)
        raw = funding.read(self.trace)
        funding.save(self.trace, dict(raw, bytes=7))
        with self.assertRaises(PermissionError):
            retire.retire(self.uid, evidence["confirmation"])
        for change in [
            {"status": 429},
            {"reason": "transport"},
            {"prompt_refusal": 0},
            {"terminal": "timeout"},
            {"usage": {}},
        ]:
            funding.save(self.trace, dict(raw, **change))
            self.assertEqual(
                list(retire.preview()), [{"uid": self.uid, "state": "blocked"}]
            )
        self.assertFalse(self.marker.exists())
        self.assertEqual(pools.snapshot()["totals"]["held"], 1)

    def test_live_lock_or_lease_or_modified_request_blocks(self):
        self.prepare()
        confirmation = self.inspect()["confirmation"]
        for path in (
            self.invoice / "pool.lock",
            pools.home() / "scheduler.lock",
            self.lab / "funding/lock",
        ):
            with path.open("rb") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    retire.retire(self.uid, confirmation)
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("UPDATE workflow SET lease='live',expiry=?", (time.time() + 60,))
        with self.assertRaises(PermissionError):
            retire.retire(self.uid, confirmation)
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("UPDATE workflow SET lease=NULL,expiry=NULL")
        with closing(sqlite3.connect(self.queue)) as db, db:
            db.execute(
                "UPDATE pool_jobs SET prompt=?",
                (encode({"task": "changed"}).decode(),),
            )
        self.assertEqual(
            list(retire.preview()), [{"uid": self.uid, "state": "blocked"}]
        )
        self.assertFalse(self.marker.exists())
