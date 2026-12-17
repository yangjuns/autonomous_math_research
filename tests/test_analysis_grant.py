"""Offline-only controller tests. Neither provider nor real protocol data are used."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import model_calls, shift
from lab.store import Store, encode
from tools import analysis_grant as grant


def body(i, stage, folder):
    return encode(dict(model=grant.RATE.model, service_tier="default", store=False, tools=[],
                       tool_choice="none", max_output_tokens=grant.RATE.max_tokens,
                       reasoning={"effort": "max"}, text={"format": {"type": "json_object"}},
                       instructions="JSON", input=f"{stage} {i}"))


DONE = (dict(model=grant.RATE.model, text='{"claim":"a","proof":"b","limit":"c"}',
             usage={"cost_nusd": 150}), 150, False)


class AnalysisGrantTest(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(budget_policy, "current", return_value={"name":"test"}))
        self.now = self.enterContext(patch("time.time", return_value=101))
        self.enterContext(patch.object(grant.protocol, "plan", return_value=[f"topic {i}" for i in range(30)]))
        self.body = self.enterContext(patch.object(grant.protocol, "body", side_effect=body))
        self.read_key = self.enterContext(patch.object(grant.astra_access, "read_key", return_value="test-only"))
        self.send = self.enterContext(patch.object(grant.study, "_request", return_value=DONE))
        funding.save(self.lab/"shift-budget.json", dict(start=100, end=200, claims={}, cap_nusd=grant.CAP))
        self.key = grant.activate(101, 200)
        self.folder = self.lab/"funding"/self.key
        self.read_key.assert_not_called()
        self.send.assert_not_called()

    def test_single_grant_limits_and_frozen_cohort(self):
        self.assertEqual(grant.RATE.bound*grant.MAX_CALLS, 199065600000)
        self.assertEqual(shift.active()["claims"], {"funding/"+self.key: 200000000000})
        s = Store(self.folder/"trial")
        with closing(s.db):
            frozen = s.read(s.claim(grant.GRANT)["spec"])
            cohort = s.read(frozen["cohort"])
            self.assertEqual(cohort["purpose"], model_calls.INDEPENDENT_BATCH)
            self.assertEqual(len({p["plan"] for p in cohort["plans"]}), 120)
            self.assertEqual(model_calls.cohort_limit(s, frozen["cohort"],
                             cohort["plans"][0]["plan"], "independent"), 120)
        (self.lab/grant.POINTER).unlink()
        with self.assertRaises(PermissionError):
            grant.activate(101, 200)

    def test_parallel_and_replay(self):
        gate = Barrier(2, timeout=5)
        def send(*args):
            gate.wait()
            return DONE
        self.send.side_effect = send
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda i: grant.call(i, "propose"), [0, 1]))
        self.assertEqual([r["state"] for r in replies], ["done","done"])
        self.assertEqual(grant.call(0, "propose"), replies[0])
        self.body.side_effect = lambda *args: body(0, "propose", self.folder)
        self.assertEqual(grant.call(2, "propose")["state"], "blocked")
        self.assertEqual(self.send.call_count, 2)

    def test_invalid_paid_answer_does_not_stop_other_lineages(self):
        self.send.return_value = (dict(error="invalid answer"), 30, False)
        self.assertEqual(grant.call(0,"propose")["state"], "failed")
        self.send.return_value = DONE
        self.assertEqual(grant.call(0,"propose")["state"], "failed")
        self.body.side_effect = ValueError("missing predecessor")
        self.assertEqual(grant.call(0,"derive")["state"], "blocked")
        self.body.side_effect = body
        self.assertEqual(grant.call(1,"propose")["state"], "done")
        self.assertEqual(self.send.call_count, 2)

    def test_concurrent_duplicate_uses_one_reservation(self):
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda i: grant.call(i, "propose"), [2]*4))
        self.assertIn("done", {r["state"] for r in replies})
        self.send.assert_called_once()
        self.read_key.assert_called_once()
        self.assertEqual(grant.call(2, "propose")["state"], "done")
        self.send.assert_called_once()

    def test_changed_budget_and_stop_prevent_dispatch(self):
        budget = self.folder/"trial"/"budget.json"
        funding.save(budget, dict(grant._caps(), total_nusd=grant.CAP+1))
        self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        funding.save(budget, grant._caps())
        (self.lab/"STOP").touch()
        self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        self.read_key.assert_not_called()
        self.send.assert_not_called()

    def test_transport_exception_holds_and_blocks_next_dispatch(self):
        self.send.side_effect = TimeoutError()
        self.assertEqual(grant.call(0, "propose")["state"], "held")
        self.assertEqual(grant.call(0, "propose")["state"], "held")
        self.assertEqual(grant.call(1, "propose")["state"], "blocked")
        self.send.assert_called_once()

    def test_unsettled_stops_and_replays_without_dispatch(self):
        self.send.return_value = (dict(error="http", http_status=429), None, True)
        result = grant.call(0,"propose")
        self.assertEqual((result["state"],result["http_status"]), ("held",429))
        self.assertEqual(grant.call(0,"propose"), result)
        self.assertEqual(grant.call(1,"propose")["state"], "blocked")
        self.send.assert_called_once()
        s = Store(self.folder/"trial")
        with closing(s.db):
            self.assertEqual(model_calls.balance(s)["reserved_nusd"], grant.RATE.bound)

    def test_missing_secret_halts(self):
        self.read_key.side_effect = FileNotFoundError()
        self.assertEqual(grant.call(0,"propose")["state"], "blocked")
        self.read_key.side_effect = None
        self.assertEqual(grant.call(1,"propose")["state"], "blocked")
        self.read_key.assert_called_once()
        self.send.assert_not_called()

    def test_invalid_requests_and_expiry(self):
        for i,stage in ((30,"propose"),(120,"derive"),(-1,"verify"),(True,"propose"),(0,"other")):
            self.assertEqual(grant.call(i,stage)["state"], "blocked")
        self.body.side_effect = lambda *args: body(*args).replace(b'"max"',b'"high"')
        self.assertEqual(grant.call(0,"propose")["state"], "blocked")
        self.body.side_effect = body
        self.now.return_value = 200
        self.assertEqual(grant.call(1,"propose")["state"], "blocked")
        self.read_key.assert_not_called()
        self.send.assert_not_called()
