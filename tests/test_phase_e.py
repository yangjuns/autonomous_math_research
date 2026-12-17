import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from unittest.mock import patch

import phase_e
from lab import model_calls, research, research_sat
from lab.providers import Provider
from lab.store import Store
from tests.test_research import (
    BOUND,
    SAT,
    TARGET,
    TEST,
    CampaignFixture,
    decision,
)


class PhaseE(CampaignFixture):
    def test_restart_at_settled_challenge(self):
        plan = self.plan()
        with (
            patch.object(research_sat, "check", research_sat.check),
            patch("phase_e.os._exit", side_effect=SystemExit(phase_e.INTERRUPTED)),
            self.assertRaises(SystemExit) as exit_status,
        ):
            phase_e.interrupt_on_challenge()
            self.dispatch(plan, decision("propose"), BOUND, TEST)
        self.assertEqual(exit_status.exception.code, phase_e.INTERRUPTED)
        before = research.status(self.s, plan)
        self.assertEqual(before["pending"], "resume")
        self.assertEqual(before["steps"], 2)
        self.assertEqual(
            self.s.sql("SELECT count(*) FROM research_checks").fetchone()[0], 0
        )
        self.restart()
        after = self.dispatch(plan, one=True)
        self.assertEqual(after["calls"], 3)
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(
            after["attempts"][-1], dict(before["attempts"][-1], decision="commit")
        )
        self.assertIn("witness", after["records"][-1])

    def test_freeze_requires_distinct_cases_and_both_kinds(self):
        cases = [dict(SAT, question=f"Case {n}") for n in range(20)]
        profile = dict.fromkeys(phase_e.research_calls.ROLES, 20)

        def freeze():
            return phase_e.freeze(self.s, cases, self.agent, profile, 3000)

        with self.assertRaisesRegex(ValueError, "SAT and formal"):
            freeze()
        cases[-1] = cases[0]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            freeze()
        cases[-1] = TARGET
        with patch("lab.proof_verifier.load") as verifier:
            verifier.return_value.fingerprint = "test"
            key = freeze()
            self.assertEqual(key, freeze())
            cohort = self.s.read(key)
            self.assertEqual(
                [c["restart"] for c in cohort["plans"]], [True] * 19 + [False]
            )
            self.assertEqual(self.requests, [])
            self.budget(4999)
            with self.assertRaisesRegex(ValueError, "budget changed"):
                phase_e.run(self.s, key, None)
            self.assertFalse((self.root / key / "01.start").exists())

    def test_parallel_plans_overlap_with_shared_accounting(self):
        plans = [self.plan(dict(SAT, question=str(i))) for i in range(3)]
        cohort = self.s.put({"workers": 2, "plans": [{"plan": p} for p in plans[:2]]})
        self.budget(1000)
        ready = Barrier(3, timeout=5)
        release = Event()

        def post(payload, key):
            ready.wait()
            release.wait(5)
            return {
                "model": payload["model"],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 10,
                    "total_tokens": 30,
                },
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(decision("stop"))},
                    }
                ],
            }

        def launch(plan):
            store = Store(self.root)
            try:
                return research.run(store, approve_plan=plan, approve_cohort=cohort)
            finally:
                store.db.close()

        with self.assertRaisesRegex(PermissionError, "outside"):
            launch(plans[-1])
        with (
            patch.object(Provider, "post", side_effect=post),
            ThreadPoolExecutor(2) as pool,
        ):
            jobs = [pool.submit(launch, plan) for plan in plans[:2]]
            try:
                ready.wait()
                self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 1000)
                with self.assertRaises(BlockingIOError):
                    launch(plans[0])
                with self.assertRaises(BlockingIOError):
                    research.run(self.s, approve_plan=plans[-1])
                with self.assertRaisesRegex(RuntimeError, "occupied"):
                    model_calls.reserve(self.s, "extra", "input", self.agent)
                op = self.s.sql("SELECT operation FROM cohort_leases").fetchone()[0]
                with self.assertRaisesRegex(RuntimeError, "in progress"):
                    model_calls.reconcile(self.s, op, 100, "receipt")
                self.s.pause(True)
            finally:
                release.set()
            for job in jobs:
                self.assertEqual(job.result()["calls"], 1)
        self.assertEqual(model_calls.balance(self.s)["spent_nusd"], 200)
        self.assertFalse(model_calls.outstanding(self.s))
        self.assertFalse(self.s.sql("SELECT * FROM cohort_leases").fetchall())

    def test_competing_hold_waits_without_reserving_and_observes_pause(self):
        self.budget(500)
        group = self.s.put(
            {"workers": 2, "plans": [{"plan": str(i)} for i in range(1, 4)]}
        )

        def campaign(i):
            return model_calls.Campaign(
                str(i), 500, "director", None, 1, 1, 1, 0, group
            )

        model_calls.reserve(self.s, "first", "a", self.agent, campaign=campaign(1))
        with (
            patch(
                "lab.model_calls.time.sleep", side_effect=lambda _: self.s.pause(True)
            ),
            self.assertRaisesRegex(PermissionError, "paused"),
        ):
            model_calls.call(
                self.s, "second", self.agent, {}, "fake", campaign=campaign(2)
            )
        self.assertEqual(len(model_calls.outstanding(self.s)), 1)
        self.assertFalse(self.requests)
        self.s.pause(False)
        model_calls.settle(self.s, "first", {}, 1)
        with self.assertRaises(model_calls.BudgetRefusal):
            model_calls.reserve(self.s, "second", "b", self.agent, campaign=campaign(2))

    def test_expired_peer_cannot_clear_live_lease(self):
        group = self.s.put(
            {"workers": 2, "plans": [{"plan": str(i)} for i in range(1, 4)]}
        )

        def campaign(i):
            return model_calls.Campaign(
                str(i), 500, "director", None, 1, 1, 1, 0, group
            )

        self.s.clock = lambda: 10
        model_calls.reserve(self.s, "first", "a", self.agent, campaign=campaign(1))
        self.s.clock = lambda: 20
        model_calls.reserve(self.s, "second", "b", self.agent, campaign=campaign(2))
        with self.assertRaisesRegex(RuntimeError, "occupied"):
            model_calls.reserve(self.s, "third", "c", self.agent, campaign=campaign(3))
        self.s.clock = lambda: 41 + self.agent.timeout
        self.assertEqual(model_calls.settle(self.s, "first", {}, 1)["error"], "expired")
        self.assertEqual(model_calls.settle(self.s, "second", {}, 2), {})
        self.assertEqual(model_calls.balance(self.s)["spent_nusd"], 3)

    def test_eight_slots_share_the_root_limit(self):
        plans = [{"plan": str(i)} for i in range(9)]
        cohort = self.s.put({"workers": 8, "plans": plans})
        self.budget(4000)

        def reserve(i):
            op = str(i)
            campaign = model_calls.Campaign(
                op, 500, "director", None, 1, 1, 1, 0, cohort
            )
            model_calls.reserve(self.s, op, "input", self.agent, campaign=campaign)

        for i in range(8):
            reserve(i)
        self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 4000)
        with self.assertRaisesRegex(RuntimeError, "occupied"):
            reserve(8)
        model_calls.settle(self.s, "0", {}, 1)
        with self.assertRaises(model_calls.PeerReservation):
            reserve(8)
        model_calls.settle(self.s, "1", {}, 1)
        reserve(8)
        self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 3500)
        invalid = self.s.put(
            {"workers": model_calls.MAX_COHORT_WORKERS + 1, "plans": plans}
        )
        with self.assertRaises(ValueError):
            model_calls.cohort_limit(self.s, invalid, "0")
