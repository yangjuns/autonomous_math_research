"""Exercise the real ten-slot controller and ledger with no provider access."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Lock
import time
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import mission, shift
from lab.providers import parse
from lab.store import encode
from tools import separation as ctl, separation_status as status


class SeparationRefill(unittest.TestCase):
    def setUp(self):
        # Keep the original queue pressure even as the live grant capacity changes.
        self.enterContext(patch.object(ctl.protocol, "MAX_WORKERS", 10))
        topics = tuple(f"synthetic input {i}" for i in range(13))
        cap = 2 * len(topics) * ctl.RATE.bound
        batch = ctl.agenda.Study("refill-test", "refill", "JSON", topics, "offline", cap)
        self.enterContext(patch.multiple(ctl.agenda, CURRENT=batch, STUDIES=(batch,)))
        self.enterContext(patch.object(ctl.protocol, "STUDIES", (batch,)))
        self.enterContext(patch.multiple(ctl, TOPICS=topics, WORKERS=10, MAX_CALLS=2 * len(topics), CAP=cap,
                                         POINTER=batch.pointer, LOCK=Path(batch.pointer).with_suffix(".lock").name))
        batches = {batch.pointer: (topics, cap)}
        self.enterContext(patch.multiple(status, BATCHES=batches, INDEPENDENT_POINTERS=batches))
        lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", lab))
        self.enterContext(patch.object(mission, "PROOF", lab / "proof.json"))
        self.enterContext(patch.object(budget_policy, "current", return_value={"name": "fixture"}))
        self.enterContext(patch.object(ctl.astra_access, "read_key", return_value="offline-test-key"))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError("network")))
        self.enterContext(patch.object(ctl.transport, "_request", side_effect=self.request))
        self.enterContext(patch.object(ctl, "print", create=True))
        now = int(time.time())
        funding.save(lab / "shift-budget.json", dict(start=now-1, end=now+15000, claims={}, cap_nusd=cap))
        funding.save(mission.PROOF, dict(proof_plans={}, reviews=[dict(verified={}, at="test")]))
        self.folder = lab / "funding" / ctl.activate()
        (self.folder / "timing").mkdir()
        self.sent = []
        self.lock = Lock()
        self.full, self.advance, self.last, self.release = (Event() for _ in range(4))
        self.failures = set()
        self.throttle = False

    def request(self, body, secret, folder, op):
        prompt = parse(parse(body)["input"])
        i = ctl.TOPICS.index(prompt["question"])
        stage = "draft" if prompt["draft"] is None else "audit"
        self.assertEqual(op, ctl.operation(i, stage))
        if stage == "audit":
            self.assertEqual(prompt["draft"]["proof"], str(i))
        funding.save(folder / "timing" / op, dict(at=time.time(), ms=0, sent_ms=0, state="sent"))
        with self.lock:
            self.sent.append((i, stage))
            if len(self.sent) == 10:
                self.full.set()
        if i < 10 and stage == "draft":
            self.assertTrue((self.advance if i == 0 else self.release).wait(15))
            if self.throttle and i == 0:
                return dict(error="http", http_status=429), None, True
        if (i, stage) == (12, "audit"):
            self.last.set()
            self.assertTrue(self.release.wait(15))
        cost = ctl.RATE.input_nusd
        result = dict(model=ctl.RATE.model, usage=dict(input_tokens=1, output_tokens=0,
                      cached_tokens=0, cache_write_tokens=0, cost_nusd=cost))
        if (i, stage) in self.failures:
            result["error"] = "invalid answer"
        else:
            result["text"] = encode(dict(claim="test", proof=str(i), limit="fixture")).decode()
        return result, cost, False

    def test_refill_and_isolated_failures_while_nine_original_drafts_are_pending(self):
        self.failures = {(10, "draft"), (11, "audit")}
        with ThreadPoolExecutor(1) as runner:
            run = runner.submit(ctl.run)
            try:
                self.assertTrue(self.full.wait(10))
                self.assertCountEqual(self.sent, [(i, "draft") for i in range(10)])
                self.assertEqual(ctl.call(10, "draft")["state"], "blocked")
                self.assertEqual(ctl.call(0, "draft")["state"], "held")
                first = status.summary(time.time())
                self.assertEqual((first["active"], first["peak"], first["stages"]["draft"]), (10, 10, 10))
                self.assertEqual(first["reserved"], 10 * ctl.RATE.bound / 1e9)
                self.advance.set()
                self.assertTrue(self.last.wait(10))
                self.assertEqual(self.sent[10:], [(0, "audit"), (10, "draft"), (11, "draft"),
                                                  (11, "audit"), (12, "draft"), (12, "audit")])
                current = status.summary(time.time())
                self.assertEqual(current["stages"], dict(draft=9, audit=1))
                self.assertEqual((current["peak"], current["reviews"], current["failed"]), (10, 1, 2))
            finally:
                self.advance.set()
                self.release.set()
            self.assertEqual(run.result(), 0)
        self.assertEqual(ctl.run(), 0)
        self.assertCountEqual(self.sent, [(i, stage) for i in range(13) for stage in ("draft", "audit")
                                          if (i, stage) != (10, "audit")])
        end = status.summary(time.time())
        self.assertEqual((end["active"], end["held"], end["reserved"], end["peak"]), (0, 0, 0, 10))
        self.assertEqual((end["drafts"], end["reviews"], end["failed"]), (12, 11, 2))
        self.assertEqual(end["spent"], 25 * ctl.RATE.input_nusd / 1e9)
        with closing(sqlite3.connect(self.folder / "trial/lab.db")) as db:
            self.assertEqual(db.execute("SELECT count(*), count(DISTINCT plan), count(DISTINCT turn), "
                                        "max(attempt) FROM research_attempts").fetchone(), (25, 10, 25, 1))
            self.assertEqual(db.execute("SELECT count(*) FROM cohort_leases").fetchone(), (0,))

    def test_stop_drains_existing_drafts_without_audits_or_refills(self):
        with ThreadPoolExecutor(1) as runner:
            run = runner.submit(ctl.run)
            try:
                self.assertTrue(self.full.wait(10))
                (shift.LAB / "STOP").touch()
            finally:
                self.advance.set()
                self.release.set()
            self.assertEqual(run.result(), 1)
        self.assertCountEqual(self.sent, [(i, "draft") for i in range(10)])
        end = status.summary(time.time())
        self.assertEqual((end["drafts"], end["reviews"], end["reserved"], end["active"]), (10, 0, 0, 0))

    def test_rate_limit_prevents_refill_and_keeps_one_unsettled_reservation(self):
        self.throttle = True
        held = Event()
        ctl.print.side_effect = lambda n, stage, state, usd, **kw: held.set() if state == "held" else None
        with ThreadPoolExecutor(1) as runner:
            run = runner.submit(ctl.run)
            try:
                self.assertTrue(self.full.wait(10))
                self.advance.set()
                self.assertTrue(held.wait(10))
                self.assertEqual(ctl.call(10, "draft")["state"], "blocked")
                current = status.summary(time.time())
                self.assertEqual((current["state"], current["active"], current["held"]), ("stopped", 9, 1))
            finally:
                self.advance.set()
                self.release.set()
            self.assertEqual(run.result(), 1)
        self.assertEqual(ctl.run(), 1)
        self.assertCountEqual(self.sent, [(i, "draft") for i in range(10)])
        end = status.summary(time.time())
        self.assertEqual((end["state"], end["active"], end["held"]), ("stopped", 0, 1))
        self.assertEqual((end["drafts"], end["reviews"], end["failed"]), (9, 0, 0))
        self.assertEqual(end["reserved"], ctl.RATE.bound / 1e9)
        self.assertEqual(end["spent"], 9 * ctl.RATE.input_nusd / 1e9)
