import json
from threading import Barrier
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO

import parallel_research as batch
from lab import model_calls
from lab.providers import Provider, HTTPStatusError
from tests.test_research import CampaignFixture


def success(payload, credential):
    return {
        "model": payload["model"],
        "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
        "choices": [
            {
                "finish_reason": "stop",
                "message": {
                    "content": json.dumps(
                        {"result": "candidate", "argument": "to check", "gap": "open"}
                    )
                },
            }
        ],
    }


class Parallel(CampaignFixture):
    def test_32_in_flight_then_reuse(self):
        self.budget(16_000)
        key = batch.freeze(self.s, "theory", [str(i) for i in range(32)], self.agent)
        self.assertEqual(self.s.read(key)["workers"], 32)
        barrier = Barrier(32, timeout=12)

        def post(payload, token):
            barrier.wait()
            return success(payload, token)

        with (
            patch.object(Provider, "post", side_effect=post) as api,
            redirect_stdout(StringIO()),
        ):
            r = batch.run(self.s, key)
            self.assertEqual(api.call_count, 32)
            self.assertEqual(r["root_balance"]["spent_nusd"], 3200)
            self.assertFalse(model_calls.outstanding(self.s))
            self.assertTrue(all(a["state"] == "unverified" for a in r["answers"]))
            self.restart()
            r = batch.run(self.s, key)
            self.assertTrue(all(a["reused"] for a in r["answers"]))
            self.assertEqual(api.call_count, 32)
            self.assertEqual(len(set(a["operation"] for a in r["answers"])), 32)

    def test_auto_budget_pause_and_payment_stop(self):
        self.budget(1100)
        key = batch.freeze(self.s, "theory", list("abcdefgh"), self.agent)
        self.assertEqual(self.s.read(key)["workers"], 2)
        with (
            patch.object(Provider, "post", side_effect=HTTPStatusError(402)) as api,
            redirect_stdout(StringIO()),
        ):
            self.s.pause(True)
            batch.run(self.s, key)
            self.assertEqual(api.call_count, 0)
            self.s.pause(False)
            r = batch.run(self.s, key)
            self.assertIn(api.call_count, (1, 2))
            self.assertEqual(len(model_calls.outstanding(self.s)), api.call_count)
            self.assertEqual(r["root_balance"]["reserved_nusd"], 500 * api.call_count)
            before = api.call_count
            batch.run(self.s, key)
            self.assertEqual(api.call_count, before)
        self.budget(1600)
        with self.assertRaisesRegex(ValueError, "budget changed"):
            batch.run(self.s, key)

    def test_throttling_cross_process_and_recovery(self):
        key = batch.freeze(self.s, "data", list("abcdefgh"), self.agent, 4)
        self.s.clock = lambda: 10

        def reserve(i):
            plan = self.s.read(key)["plans"][i]["plan"]
            c = model_calls.Campaign(plan, 500, "independent", None, 1, 1, 1, 0, key)
            model_calls.reserve(self.s, str(i), plan, self.agent, campaign=c)

        def throttle():
            return tuple(
                self.s.sql(
                    "select slots,resume_at from cohort_throttle where cohort=?", (key,)
                ).fetchone()
            )

        reserve(0)
        reserve(1)
        for i in range(2):
            model_calls.settle(
                self.s,
                str(i),
                {"error": "failed", "http_status": 429, "retry_seconds": 8},
                None,
            )
        self.assertEqual(throttle(), (2, 18))
        self.restart()
        self.s.clock = lambda: 17
        with self.assertRaises(model_calls.PeerReservation):
            reserve(2)
        self.s.clock = lambda: 18
        reserve(2)
        reserve(3)
        with self.assertRaises(model_calls.PeerReservation):
            reserve(4)
        for i in (2, 3):
            model_calls.settle(self.s, str(i), {}, 1)
        self.assertEqual(throttle(), (3, 18))
        self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 1000)

    def test_one_slot_429_no_resend(self):
        key = batch.freeze(self.s, "theory", ["q"], self.agent)
        with (
            patch.object(
                Provider, "post", side_effect=HTTPStatusError(429, "12")
            ) as api,
            redirect_stdout(StringIO()),
        ):
            r = batch.run(self.s, key)
            result = self.s.read(r["answers"][0]["result"])
            self.assertEqual(result["retry_seconds"], 12)
            batch.run(self.s, key)
            self.assertEqual(api.call_count, 1)
            self.assertEqual(model_calls.balance(self.s)["reserved_nusd"], 500)
