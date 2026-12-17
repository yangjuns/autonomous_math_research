"""Offline stress test for explicitly approved one-turn research batches."""

import json
import sqlite3
from contextlib import closing, redirect_stdout
from io import StringIO
from threading import Barrier
from unittest.mock import patch

import parallel_research as batch
from lab import model_calls
from lab.providers import Provider
from tests.test_parallel_research import success
from tests.test_research import CampaignFixture


class ScaleParallel(CampaignFixture):
    def test_limits(self):
        questions = [str(i) for i in range(121)]
        self.budget(121 * self.agent.bound)
        default = batch.freeze(self.s, "notes", questions, self.agent)
        self.assertEqual(self.s.read(default)["workers"], 120)
        with self.assertRaises(ValueError):
            batch.freeze(self.s, "notes", questions, self.agent, 121)
        self.budget(100 * self.agent.bound - 1)
        with self.assertRaises(ValueError):
            batch.freeze(self.s, "notes", questions, self.agent, 100)

    def test_full_capacity_reserved_together_then_reused(self):
        count = 120
        questions = [f"Independent question {i}" for i in range(count)]
        self.budget(count * self.agent.bound)
        key = batch.freeze(self.s, "notes", questions, self.agent, count)
        frozen = self.s.read(key)
        self.assertEqual(frozen["peak_reservation_nusd"], count * self.agent.bound)
        with self.assertRaises(ValueError):
            model_calls.cohort_limit(
                self.s, key, frozen["plans"][0]["plan"], "director"
            )

        peak = []

        def check_peak():
            with closing(sqlite3.connect(self.root / "lab.db")) as db:
                peak.append(
                    db.execute(
                        """SELECT count(DISTINCT plan), count(DISTINCT operation), sum(bound)
                       FROM cohort_leases JOIN model_calls ON operation=id
                       WHERE cohort=? AND cost IS NULL AND result IS NULL""",
                        (key,),
                    ).fetchone()
                )

        gate = Barrier(count, action=check_peak, timeout=20)

        def post(payload, token):
            gate.wait()
            question = json.loads(payload["messages"][1]["content"])["question"]
            response = success(payload, token)
            response["choices"][0]["message"]["content"] = json.dumps(
                {"result": question, "argument": "test", "gap": "test"}
            )
            return response

        with (
            patch.object(Provider, "credential", return_value="offline"),
            patch.object(Provider, "post", side_effect=post) as api,
            redirect_stdout(StringIO()),
        ):
            r = batch.run(self.s, key)
            self.assertEqual(peak, [(count, count, count * self.agent.bound)])
            self.assertEqual(r["root_balance"]["spent_nusd"], 100 * count)
            self.assertEqual(r["root_balance"]["reserved_nusd"], 0)
            self.assertEqual(
                self.s.sql("SELECT count(*) FROM cohort_leases").fetchone()[0], 0
            )
            self.assertEqual(
                [
                    json.loads(self.s.read(a["result"])["text"])["result"]
                    for a in r["answers"]
                ],
                questions,
            )
            self.restart()
            again = batch.run(self.s, key)
            self.assertEqual(api.call_count, count)
            self.assertTrue(all(a["reused"] for a in again["answers"]))
            self.assertEqual(again["root_balance"], r["root_balance"])
