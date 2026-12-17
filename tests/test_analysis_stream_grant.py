"""Synthetic input lineage and metering only. No real transport, approvals or sources."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import model_calls, shift
from lab.store import Store, digest, encode
from tools import analysis_stream_grant as grant


def body(i, stage, folder):
    return encode(dict(model=grant.RATE.model, service_tier="default", stream=True, store=False,
                       tools=[], tool_choice="none", max_output_tokens=grant.RATE.max_tokens,
                       reasoning={"effort": "max"}, text={"format": {"type": "json_object"}},
                       instructions="JSON", input=f"{stage} {i}"))


DONE = (dict(model=grant.RATE.model, text='{"claim":"a","proof":"b","limit":"c"}',
             usage={"cost_nusd": 150}), 150, False)
IO = (dict(error="transport"), None, False)


class StreamGrantTest(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(budget_policy, "current", return_value={"name":"fixture"}))
        self.now = self.enterContext(patch("time.time", return_value=101))
        self.enterContext(patch.object(grant, "Store", lambda path: Store(path, clock=self.now)))
        self.source = self.enterContext(patch.object(grant.protocol, "source", return_value="b"*64))
        self.enterContext(patch.object(grant.protocol, "plan", return_value=[f"slot {i}" for i in range(30)]))
        self.body = self.enterContext(patch.object(grant.protocol, "body", side_effect=body))
        self.original_allow = grant.protocol.allow
        self.allow = self.enterContext(patch.object(grant.protocol, "allow", return_value=True))
        self.secret = self.enterContext(patch.object(grant.astra_access, "read_key", return_value="fixture-key"))
        self.send = self.enterContext(patch.object(grant.transport, "_request", return_value=DONE))
        funding.save(self.lab/"shift-budget.json", dict(start=100, end=2500, claims={}, cap_nusd=grant.CAP))
        self.key = grant.activate(101, 2400)
        self.folder = self.lab/"funding"/self.key
        self.store = grant.Store(self.folder/"trial")
        self.addCleanup(self.store.db.close)
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def halted(self):
        return grant.halted(self.store.db, self.now())

    def reserve(self, i, stage):
        s = self.store
        op = grant.operation(i, stage)
        cohort = s.read(s.claim(grant.GRANT)["spec"])["cohort"]
        s.db.create_function("analysis_stream_operation", 0, lambda: op)
        proof = s.put(dict(request_sha256=digest(body(i,stage,self.folder)), grant=self.key))
        model_calls.reserve(s, op, proof, grant.RATE, campaign=grant._campaign(s, cohort, stage=stage))
        return op

    def test_frozen_single_budget_and_ids(self):
        folder, plan = funding.load(self.lab/"funding", self.key)
        self.assertEqual(folder, self.folder)
        self.assertEqual(plan["controller"], [digest(Path(m.__file__).read_bytes())
                         for m in (grant, grant.protocol, grant.study, grant.api, grant.transport)])
        self.assertEqual((plan["workers"], plan["proposers"], plan["max_questions"]), (120, 30, 180))
        self.assertEqual((plan["max_calls"], plan["cap"]), (1000, 740*10**9))
        self.assertEqual(plan["estimate"][-1], 737280000000)
        self.assertEqual(shift.active()["claims"], {"funding/"+self.key: 740*10**9})
        ids = {grant.operation(i,stage) for stage in grant.STAGES
               for i in range(240 if stage=="propose" else 0,420)}
        self.assertEqual(len(ids), 1860)
        self.assertEqual(len(grant.PROPOSALS), 180)
        (self.lab/grant.POINTER).unlink()
        with self.assertRaises(PermissionError):
            grant.activate(101, 2400)

    def test_only_new_proposals_and_validated_unsent_handoffs(self):
        for i, stage in ((0,"propose"), (239,"propose"), (420,"repair"), (True,"derive"), (0,"wrong")):
            self.assertEqual(grant.call(i, stage)["state"], "blocked")
        self.allow.assert_not_called()
        self.allow.return_value = False
        self.assertEqual(grant.call(12, "derive")["state"], "blocked")
        self.secret.assert_not_called()
        self.allow.return_value = True
        for i, stage in ((12, "derive"), (239, "formalize"), (419, "propose")):
            self.assertEqual(grant.call(i, stage)["state"], "done")
        self.body.side_effect = lambda *args: body(419, "propose", self.folder)
        self.assertEqual(grant.call(240, "propose")["state"], "blocked")
        self.assertEqual(self.send.call_count, 3)

    def test_one_transport_exception_stays_reserved_and_no_duplicate(self):
        self.send.return_value = IO
        reply = grant.call(240, "propose")
        self.assertEqual((reply["state"], reply["error"], reply["usd"]), ("held","transport",None))
        self.send.return_value = DONE
        self.assertEqual(grant.call(240, "propose"), reply)
        self.assertEqual(grant.call(241, "propose")["state"], "done")
        self.assertFalse(self.halted())
        row = self.store.sql("SELECT result,cost,breach FROM model_calls WHERE cost IS NULL").fetchone()
        self.assertEqual(tuple(row), (grant.TRANSPORT_RESULT,None,0))
        balance = model_calls.balance(self.store)
        self.assertEqual((balance["spent_nusd"], balance["reserved_nusd"]), (150,grant.RATE.bound))
        self.assertEqual(self.send.call_count, 2)

    def test_protocol_blocks_even_unsettled_prior_dispatches(self):
        self.allow.side_effect = self.original_allow
        old = self.lab/"historical"
        s = grant.Store(old/"trial")
        self.addCleanup(s.db.close)
        cases = ((0,"derive"), (239,"verify"), (12,"formalize"), (120,"repair"))
        with patch.object(grant.protocol, "path", return_value=old):
            for i, stage in cases:
                old_grant, j = grant.protocol.previous(i, stage)
                op = old_grant.operation(j,stage)
                s.sql("INSERT INTO model_calls(id,inputs,bound) VALUES (?,?,?)", (op,"fixture",10))
                s.sql("INSERT INTO history(attempt,at,outcome) VALUES (?,?,'started')", (op,90))
                self.assertEqual(grant.call(i,stage)["state"], "blocked")
        self.assertEqual(s.sql("SELECT count(*) FROM model_calls WHERE cost IS NULL").fetchone()[0], 4)
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_thousandth_operation_stops_even_with_unused_budget(self):
        s = self.store
        evidence = s.put(DONE[0])
        ids = [grant.operation(i,stage) for stage in ("derive","verify","formalize") for i in range(420)]
        with s.transaction():
            for op in ids[:999]:
                s.db.create_function("analysis_stream_operation", 0, lambda: op)
                s.sql("INSERT INTO model_calls VALUES (?,?,?,?,?,?,0)",
                      (op, "fixture", grant.RATE.bound, evidence, 150, 100))
                s.sql("INSERT INTO history(attempt,at,outcome,evidence) VALUES (?,100,'success',?)",
                      (op,evidence))
        self.assertFalse(self.halted())
        self.assertEqual(grant.call(240, "propose")["state"], "done")
        self.assertTrue(self.halted())
        self.assertEqual(grant.call(241, "propose")["state"], "blocked")
        self.send.assert_called_once()

    def test_three_consecutive_and_late_success_cannot_clear_stop(self):
        earlier = self.reserve(300, "propose")
        self.send.return_value = IO
        for i in range(3):
            self.assertFalse(self.halted())
            self.assertEqual(grant.call(i+240, "propose")["state"], "held")
        self.assertTrue(self.halted())
        model_calls.settle(self.store, earlier, *DONE)
        self.assertTrue(self.halted())
        self.assertEqual(grant.call(250, "propose")["state"], "blocked")
        self.assertEqual(self.send.call_count, 3)

    def test_ten_total_holds_across_successes(self):
        self.send.side_effect = [IO, DONE]*10
        for i in range(19):
            self.assertFalse(self.halted())
            self.assertEqual(grant.call(i+240,"propose")["state"], "held" if i%2==0 else "done")
        self.assertTrue(self.halted())
        self.assertEqual(grant.call(400,"verify")["state"], "blocked")
        self.assertEqual(model_calls.balance(self.store)["reserved_nusd"], 10*grant.RATE.bound)

    def test_auth_limit_and_invalid_costs_fail_closed(self):
        for result in ((dict(error="http",http_status=401), None, True),
                       (dict(error="http",http_status=429), None, False),
                       (dict(error="transport"), 1, False),
                       (dict(error="transport"), None, True),
                       (dict(error="transport",http_status=403), None, False),
                       (DONE[0], 151, False), (DONE[0], True, False), (DONE[0], None, False)):
            self.send.return_value = result
            with self.subTest(result=result):
                _, cost, breach = grant._request(b"fixture","fixture",self.folder,"test")
                self.assertIsNone(cost)
                self.assertTrue(breach)
        self.send.return_value = (dict(error="http",http_status=429), None, True)
        self.assertEqual(grant.call(250,"propose")["http_status"], 429)
        self.assertTrue(self.halted())
        self.assertEqual(grant.call(251,"propose")["state"], "blocked")

    def test_proposer_and_full_worker_ceilings(self):
        for i in range(30):
            self.reserve(i+240, "propose")
        self.assertEqual(grant.call(270,"propose")["state"], "blocked")
        for i in range(90):
            self.reserve(i, "derive")
        self.assertEqual(grant.call(90,"derive")["state"], "blocked")
        self.assertEqual(model_calls.balance(self.store)["reserved_nusd"], 120*grant.RATE.bound)
        self.secret.assert_not_called()

    def test_duplicate_race_never_redispatches(self):
        started, release = Event(), Event()
        def send(*args):
            started.set()
            self.assertTrue(release.wait(5))
            return DONE
        self.send.side_effect = send
        with ThreadPoolExecutor(1) as pool:
            call = pool.submit(grant.call, 419, "propose")
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(grant.call(419,"propose")["state"], "held")
            finally:
                release.set()
            self.assertEqual(call.result()["state"], "done")
        self.send.assert_called_once()

    def test_lost_lease_stops_and_clock_and_source_are_enforced(self):
        self.source.return_value = "a"*64
        self.assertEqual(grant.call(240,"propose")["state"], "blocked")
        self.source.return_value = "b"*64
        (self.lab/"STOP").touch()
        self.assertEqual(grant.call(240,"propose")["state"], "blocked")
        (self.lab/"STOP").unlink()
        self.reserve(241, "propose")
        self.now.return_value += grant.RATE.timeout+31
        self.assertTrue(self.halted())
        self.assertEqual(grant.call(242,"propose")["state"], "blocked")
        self.now.return_value = 2400
        self.assertEqual(grant.call(243,"propose")["state"], "blocked")
        self.secret.assert_not_called()
        self.send.assert_not_called()
