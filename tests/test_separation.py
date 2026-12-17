"""No provider access. Real trial schema in a private throwaway ledger."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import shift, mission
from lab.providers import parse
from lab.store import encode
from tools import separation as ctl


class Separation(unittest.TestCase):
    def setUp(self):
        # These exercise the direct runner, which explicitly rejects pool work.
        # Use a fixed two-question grant independently of the live registry.
        if self._testMethodName in {"test_truncation_is_local_to_one_question", "test_no_retry_after_provider_failure",
                                    "test_ceiling_order_and_access", "test_no_reissue_even_if_multiple_starts"}:
            pair = ctl.agenda.NORMALIZATION
            self.enterContext(patch.object(ctl.agenda, "CURRENT", pair))
            self.enterContext(patch.multiple(ctl, POINTER=pair.pointer, LOCK=Path(pair.pointer).with_suffix(".lock").name,
                                             TOPICS=pair.questions, CAP=pair.cap, MAX_CALLS=2*len(pair.questions)))
        self.lab = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(mission, "PROOF", self.lab/"proof.json"))
        self.enterContext(patch.object(budget_policy, "current", return_value={"name":"test"}))
        self.secret = self.enterContext(patch.object(ctl.astra_access, "read_key", return_value="dummy-secret"))
        self.send = self.enterContext(patch.object(ctl.transport, "_request"))
        self.send.return_value = (dict(model=ctl.RATE.model, usage=dict(cost_nusd=8000,
            input_tokens=1,output_tokens=0,cached_tokens=0,cache_write_tokens=0),
            text=encode(dict(claim="a", proof="b", limit="c")).decode()), 8000, False)
        now = int(time.time())
        funding.save(self.lab/"shift-budget.json", dict(start=now-1,end=now+15000,claims={},cap_nusd=ctl.CAP))
        funding.save(mission.PROOF, dict(proof_plans={}, reviews=[dict(verified={},at="cut")]))
        self.key = ctl.activate()
        self.folder = self.lab/"funding"/self.key
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_ceiling_order_and_access(self):
        p = funding.read(self.folder/"plan.json")
        self.assertTrue(mission.admissible(self.folder))
        self.assertLessEqual(p["max_calls"]*p["bound"], p["cap"])
        self.assertEqual(shift.active()["claims"], {"funding/"+self.key:p["cap"]})
        with self.assertRaises(PermissionError):
            ctl.activate()
        for args in ((-1,"draft"), (True,"draft"), (0,"other"), (0,"audit")):
            self.assertEqual(ctl.call(*args)["state"],"blocked")
        self.send.assert_not_called()
        self.assertEqual(ctl.call(0, "draft")["state"], "done")
        self.assertEqual(ctl.call(1, "audit")["state"],"blocked")
        self.assertEqual(ctl.call(0, "audit")["state"], "done")
        self.assertEqual(self.send.call_count,2)
        body = parse(self.send.call_args.args[0])
        self.assertEqual((body["model"],body["reasoning"]["effort"]), ("gpt-6.3-astra","max"))
        self.assertFalse(body["store"] or body["tools"])
        self.assertEqual(parse(body["input"])["draft"]["claim"],"a")

    def test_no_reissue_even_if_multiple_starts(self):
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda _: ctl.call(0,"draft"), range(3)))
        self.send.assert_called_once()
        with patch("builtins.print"):
            self.assertEqual(ctl.run(),0)
            self.assertEqual(ctl.run(),0)
        self.assertEqual(self.send.call_count,ctl.MAX_CALLS)
        self.assertEqual(len({c.args[0] for c in self.send.call_args_list}),ctl.MAX_CALLS)

    def test_no_direct_dispatch_of_pool_grant_even_if_multiple_starts(self):
        if not ctl.pursuit.config(ctl.agenda.CURRENT):
            self.skipTest("the current grant is not a pool grant")
        with ThreadPoolExecutor(3) as pool:
            states = list(pool.map(lambda _: ctl.call(0, "draft")["state"], range(3)))
        self.assertEqual(states, ["blocked"] * 3)
        with self.assertRaisesRegex(PermissionError, "hypothesis_handoff"):
            ctl.run()
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_no_retry_after_provider_failure(self):
        self.send.return_value = dict(error="http",http_status=429),None,True
        self.assertEqual(ctl.call(0, "draft")["state"],"held")
        self.assertEqual(ctl.call(0, "draft")["state"],"held")
        self.assertEqual(ctl.call(1, "draft")["state"],"blocked")
        self.send.assert_called_once()

    def test_prior_assignment_and_unfinished_grants_block_new_study(self):
        from dataclasses import replace
        previous = ctl.agenda.CURRENT
        overlap = replace(previous, name="other", questions=(ctl.protocol.CERTIFICATES[4],))
        with patch.object(ctl.agenda, "STUDIES", (previous, overlap)), self.assertRaises(PermissionError):
            ctl._check_prior(self.folder.parent)
        old = self.lab / "separation-certificates.json"
        funding.save(old, self.key)
        from tools import separation_status
        state = dict(total=10, reviews=8, failed=1, inadmissible=0, held=0, active=1)
        with patch.object(separation_status, "_report", return_value=state):
            for changes in (dict(active=1), dict(active=0, held=1), dict(active=0, held=0)):
                state.update(changes)
                with self.assertRaises(PermissionError):
                    ctl._check_prior(self.folder.parent)
            state.update(reviews=9)
            ctl._check_prior(self.folder.parent)
        self.send.assert_not_called()

    def test_budget_change_and_stop(self):
        path = self.folder/"trial"/"budget.json"
        funding.save(path,dict(ctl.caps(), total_nusd=ctl.CAP+1))
        self.assertEqual(ctl.call(0,"draft")["state"],"blocked")
        funding.save(path,ctl.caps())
        (self.lab/"STOP").touch()
        self.assertEqual(ctl.call(0,"draft")["state"],"blocked")
        self.secret.assert_not_called()

    def test_truncation_is_local_to_one_question(self):
        valid = self.send.return_value
        self.send.return_value = (dict(model=ctl.RATE.model, usage=dict(cost_nusd=8000),
                                      error="invalid answer"),8000,False)
        self.assertEqual(ctl.call(0, "draft")["state"],"failed")
        self.send.return_value = valid
        self.assertEqual(ctl.call(1, "draft")["state"],"done")
        self.assertEqual(ctl.call(0, "audit")["state"],"blocked")
        self.assertEqual(self.send.call_count,2)

    def test_new_cutoff_closes_dispatch(self):
        funding.save(mission.PROOF,dict(proof_plans={}, reviews=[dict(verified={},at="changed")]))
        self.assertEqual(ctl.call(0,"draft")["state"],"blocked")
        self.send.assert_not_called()
