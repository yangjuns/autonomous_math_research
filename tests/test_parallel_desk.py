"""Synthetic scheduling and timeout receipts only. No live research data or calls."""
import itertools
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import strong_office as office


class ParallelDesk(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(office.strong_budget, "call", side_effect=AssertionError))
        self.enterContext(patch.object(office.cloud_office, "lease", side_effect=FileNotFoundError))
        self.enterContext(patch.object(office.time, "time", side_effect=itertools.count(100)))
        self.s = dict(since=1, jobs={}, items={}, selected=[], disputed=[], seen=[])
        self.catalogue = dict(at=1000, topics={})
        self.enterContext(patch.object(office.reference_desk, "read", return_value=self.catalogue))

    def add(self, topic, n, **extra):
        ref = f"{topic}-{n}"
        self.s["items"][ref] = dict(label=topic, question=f"条件 {ref}", draft=f"稿件 {ref}",
                                    author="author", check="原审稿", **extra)
        self.catalogue["topics"].setdefault(topic, dict(checked=[{"limit": topic}], leads=[{"id": topic}]))
        return ref

    def jobs(self, kind):
        return [j for j in self.s["jobs"].values() if j["kind"] == kind]

    def test_while_chief_is_busy_only_new_candidates_can_enter_desk(self):
        offered = [self.add("projection", n) for n in range(6)]
        office.enqueue(self.s, "所长", "在途", "direct", dict(candidates=dict.fromkeys(offered)))
        direct, = self.jobs("direct")
        direct["state"] = "running"
        extras = [self.add("matching", n) for n in range(2)]
        office.intake(self.s, 1000)
        self.assertEqual(self.s["selected"], extras)
        for kind in ("expert", "review"):
            self.assertEqual([job["subject"] for job in self.jobs(kind)], extras)
        self.assertIn("bibliography", self.jobs("expert")[0]["prompt"])
        self.assertNotIn("bibliography", self.jobs("review")[0]["prompt"])
        self.assertNotIn("原审稿", str(self.jobs("review")[0]["prompt"]))
        old = set(self.s["jobs"])
        office.intake(self.s, 1015)
        self.assertEqual(set(self.s["jobs"]), old)
        self.assertEqual(self.jobs("direct"), [direct])
        answer = dict(advice="核对", priorities=offered[:1])
        office.finish(self.s, direct, dict(state="done", text=office.encode(answer).decode()))
        self.assertEqual(self.s["selected"], extras + offered[:1])
        self.assertEqual(self.jobs("review")[-1]["lane"], "director")

    def test_distinct_scopes_share_only_one_oversight_job_per_catalogue(self):
        for topic in ("projection", "matching"):
            self.add(topic, 0)
            self.add(topic, 1)
        self.add("algebra", 0)
        self.catalogue["topics"]["algebra"]["checked"] = []
        office.parallel_desk(self.s, office.screen(self.s), 1000)
        checks = self.jobs("oversight")
        self.assertEqual({j["prompt"]["topic"] for j in checks}, {"projection", "matching"})
        self.assertEqual(len(checks), 2)
        self.assertTrue(all(j["lane"] == "literature" for j in checks))
        self.assertFalse(self.s["selected"])
        for job in checks:
            job["state"] = "done"
        office.parallel_desk(self.s, self.catalogue, 1030)
        self.assertEqual(len(self.jobs("oversight")), 2)
        self.catalogue["topics"]["matching"] = dict(checked=[{"limit":"新范围"}], leads=[{"id":"ref"}])
        office.parallel_desk(self.s, office.screen(self.s), 1045)
        self.assertEqual(len(self.jobs("oversight")), 3)

    def test_reserves_five_and_rechecks_do_not_duplicate_an_exact_copy(self):
        for n in range(7):
            self.add("projection", n)
        items = self.s["items"]
        items["projection-7"] = dict(items["projection-0"])
        items["projection-8"] = dict(items["projection-0"], question="条件 projection+0")
        office.intake(self.s, 1000)
        self.assertEqual(self.s["duplicates"], {"projection-7":"projection-0"})
        self.assertEqual(len(self.s["selected"]), 3)
        direct, = self.jobs("direct")
        self.assertEqual(len(direct["prompt"]["candidates"]), 5)
        self.assertIn("projection-8", direct["prompt"]["candidates"])
        for ref in ("projection-0", "projection-7"):
            office.assign(self.s, ref, "director")
        self.assertEqual(len(self.jobs("expert")), 3)

    def test_small_capacity_keeps_the_two_reviews_together_and_prioritizes_director(self):
        first = self.add("projection", 0)
        second = self.add("matching", 0)
        for ref in (first, second):
            office.assign(self.s, ref, "desk")
        office.enqueue(self.s, "部门督导", "来源督导", "oversight", {})
        office.enqueue(self.s, "所长", "调度", "direct", {})
        self.s["ceiling"] = 3
        picks = [self.s["jobs"][k] for k in office.choose(self.s, 1000)]
        self.assertEqual([j["kind"] for j in picks], ["direct", "expert", "review"])
        self.assertEqual([j["subject"] for j in picks[1:]], [first, first])
        self.assertFalse(office.choose(self.s, 1001))
        self.s["ceiling"] = 1
        for job in picks:
            job["state"] = "done"
        self.assertEqual(len(office.choose(self.s, 1002)), 1)

    def test_stale_or_future_metadata_stop_and_small_window(self):
        for n in range(9):
            self.add("projection", n)
        refs = office.screen(self.s)
        for params, now in (({}, 3400), ({}, 999), (dict(stop="停派"), 1000),
                            (dict(ceiling=1), 1000), (dict(deferred=["保留"]), 1000)):
            office.parallel_desk(dict(self.s, **params), refs, now)
            self.assertFalse(self.s["jobs"])


class TimeoutIsolation(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(office.strong_budget, "call", side_effect=AssertionError))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        trial = self.folder / "trial"
        self.objects = trial / "objects"
        self.objects.mkdir(parents=True)
        self.db = sqlite3.connect(trial / "lab.db", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE model_calls(id TEXT PRIMARY KEY, result TEXT, cost INTEGER, breach INTEGER)")
        self.task = office.digest(b"synthetic task")
        self.held = dict(kind="direct", state="held", seconds=420)
        self.receipt()

    def receipt(self, error="transport", cost=None, breach=0):
        data = office.encode(dict(error=error))
        key = office.digest(data)
        (self.objects / key).write_bytes(data)
        self.db.execute("INSERT OR REPLACE INTO model_calls VALUES(?,?,?,?)", (self.task, key, cost, breach))
        return self.objects / key

    def test_only_matched_unsettled_intact_chief_transport_qualifies(self):
        check = office.director_timeout
        self.assertTrue(check(self.folder, self.task, self.held))
        self.assertFalse(check(self.folder, "other", self.held))
        for change in (dict(kind="review"), dict(state="failed"), dict(seconds=419.999)):
            self.assertFalse(check(self.folder, self.task, dict(self.held, **change)))
        for options in (dict(error="http"), dict(error="invalid response"), dict(cost=0), dict(breach=1)):
            self.receipt(**options)
            self.assertFalse(check(self.folder, self.task, self.held))
        path = self.receipt()
        path.write_bytes(b'{"error":"transport"}')
        self.assertFalse(check(self.folder, self.task, self.held))
        path.unlink()
        self.assertFalse(check(self.folder, self.task, self.held))

    def test_three_chief_timeouts_stop_without_retry_or_erasing_worker_failures(self):
        s = dict(parallel=8, failures=2, streak=0)
        for i in range(3):
            office.adapt(s, self.held, isolated=True)
            self.assertEqual(s["chief_timeouts"], i+1)
            self.assertEqual((s["parallel"], s["failures"]), (8, 2))
            self.assertEqual(bool(s.get("stop")), i == 2)
        self.assertEqual(self.db.execute("SELECT cost FROM model_calls").fetchall(), [(None,)])

    def test_worker_success_does_not_interrupt_chief_streak_but_chief_success_does(self):
        s = {}
        office.adapt(s, self.held, isolated=True)
        office.adapt(s, dict(kind="expert", state="done"))
        self.assertEqual(s["chief_timeouts"], 1)
        office.adapt(s, dict(kind="direct", state="done"))
        self.assertEqual(s["chief_timeouts"], 0)

    def test_non_timeout_chief_errors_break_the_isolated_streak(self):
        for other in (dict(state="failed", invalid_format=True), dict(state="held"), dict(state="failed")):
            s = {}
            office.adapt(s, self.held, isolated=True)
            office.adapt(s, self.held, isolated=True)
            office.adapt(s, dict(kind="direct", **other))
            office.adapt(s, self.held, isolated=True)
            self.assertEqual(s["chief_timeouts"], 1)
            self.assertNotIn("stop", s)

    def test_other_errors_keep_the_normal_backoff(self):
        s = {}
        for failures, state in enumerate(("failed", "held", "blocked"), 1):
            office.adapt(s, dict(kind="review", state=state))
            self.assertEqual(s["failures"], failures)
            self.assertEqual(s["parallel"], (6, 3, 2)[failures-1])
        self.assertTrue(s["stop"])
        chief = {}
        office.adapt(chief, self.held)
        self.assertEqual(chief["parallel"], 6)
        self.assertEqual(chief["failures"], 1)
        office.adapt(chief, dict(kind="direct", state="failed", invalid_format=True))
        self.assertEqual(chief["failures"], 1)
