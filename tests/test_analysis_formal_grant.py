"""Isolated grants only. The source, compiler outcomes, key and transport are synthetic."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import model_calls, shift
from lab.store import Store, digest, encode
from tools import analysis_formal_grant as grant


def payload(i, stage, folder):
    return encode(dict(stream=True, model=grant.RATE.model, service_tier="default", store=False, tools=[],
                       tool_choice="none", max_output_tokens=grant.RATE.max_tokens,
                       reasoning={"effort": "max"}, text={"format": {"type": "json_object"}},
                       instructions="JSON", input=f"{stage} {i}"))


DONE = (dict(model=grant.RATE.model, text='{"claim":"a","proof":"b","limit":"c"}',
             usage={"cost_nusd": 150}), 150, False)


class FormalGrantTest(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(budget_policy, "current", return_value={"name":"fixture"}))
        self.now = self.enterContext(patch("time.time", return_value=101))
        self.source = self.enterContext(patch.object(grant.protocol, "source", return_value="b"*64))
        self.enterContext(patch.object(grant.protocol, "plan", return_value=[f"family {i}" for i in range(8)]))
        self.body = self.enterContext(patch.object(grant.protocol, "body", side_effect=payload))
        self.secret = self.enterContext(patch.object(grant.astra_access, "read_key", return_value="fixture-key"))
        self.send = self.enterContext(patch.object(grant.transport, "_request", return_value=DONE))
        funding.save(self.lab/"shift-budget.json", dict(start=100, end=200, claims={}, cap_nusd=grant.CAP))
        self.key = grant.activate(101, 200)
        self.folder = self.lab/"funding"/self.key
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_separate_grant_hash_and_limits(self):
        folder, plan = funding.load(self.lab/"funding", self.key)
        self.assertEqual(self.key, digest(encode(plan)))
        self.assertEqual(plan["source"], "b"*64)
        self.assertEqual(plan["controller"], [digest(Path(m.__file__).read_bytes())
                         for m in (grant, grant.protocol, grant.study, grant.api, grant.transport)])
        self.assertEqual((plan["workers"], plan["max_calls"], plan["cap"]), (30, 480, 360*10**9))
        self.assertEqual(plan["bound"]*plan["max_calls"], 353894400000)
        self.assertLessEqual(plan["estimate"][-1], plan["cap"])
        self.assertEqual(shift.active()["claims"], {"funding/"+self.key: 360*10**9})
        self.assertFalse((self.lab/"analysis-questions.json").exists())
        ops = {grant.operation(i, stage) for i in range(240) for stage in ("formalize","repair")}
        self.assertEqual(len(ops), 480)
        s = Store(folder/"trial")
        with closing(s.db):
            frozen = s.read(s.claim(grant.GRANT)["spec"])
            self.assertEqual(frozen["decision"], funding.read(folder/"decision.json"))
            self.assertEqual(frozen["decision"]["authorized_usd"], 360)
            cohort = s.read(frozen["cohort"])
            self.assertEqual(cohort["purpose"], model_calls.INDEPENDENT_BATCH)
            self.assertEqual(len({p["plan"] for p in cohort["plans"]}), 30)
        with self.assertRaises(PermissionError):
            grant.activate(101, 200)
        (self.lab/grant.POINTER).unlink()
        with self.assertRaises(PermissionError):
            grant.activate(101, 200)

    def test_only_validated_inputs_then_failed_compilation_allow_one_repair(self):
        admitted, failures = set(), set()
        def gated(i, stage, folder):
            if i not in admitted or (stage == "repair" and i not in failures):
                raise ValueError("missing evidence")
            return payload(i, stage, folder)
        self.body.side_effect = gated
        self.assertEqual(grant.call(119, "formalize")["state"], "blocked")
        self.secret.assert_not_called()
        admitted.add(119)
        first = grant.call(119, "formalize")
        self.assertEqual(first["state"], "done")
        self.assertEqual(grant.call(119, "formalize"), first)
        self.assertEqual(grant.call(119, "repair")["state"], "blocked")
        failures.add(119)
        with ThreadPoolExecutor(4) as pool:
            states = list(pool.map(lambda i: grant.call(i, "repair")["state"], [119]*4))
        self.assertIn("done", states)
        self.assertEqual(grant.call(119, "repair")["state"], "done")
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(self.secret.call_count, 2)
        s = Store(self.folder/"trial")
        with closing(s.db):
            balance = model_calls.balance(s)
            self.assertEqual((balance["spent_nusd"], balance["reserved_nusd"]), (300, 0))

    def test_missing_failed_or_changed_formalization_never_allows_repair(self):
        self.assertEqual(grant.call(0, "repair")["state"], "blocked")
        self.send.return_value = (dict(error="invalid answer"), 30, False)
        self.assertEqual(grant.call(0, "formalize")["state"], "failed")
        self.assertEqual(grant.call(0, "repair")["state"], "blocked")
        self.send.return_value = DONE
        self.assertEqual(grant.call(1, "formalize")["state"], "done")
        self.body.side_effect = lambda i, stage, folder: payload(2 if stage=="formalize" else i, stage, folder)
        self.assertEqual(grant.call(1, "repair")["state"], "blocked")
        self.assertEqual(grant.call(1, "formalize")["state"], "blocked")
        self.assertEqual(self.send.call_count, 2)

    def test_refill_requires_its_own_predecessor_under_same_cap(self):
        self.assertEqual(grant.call(0, "formalize")["state"], "done")
        self.assertEqual(grant.call(120, "repair")["state"], "blocked")
        for i in (120, 239):
            self.assertEqual(grant.call(i, "formalize")["state"], "done")
            self.assertEqual(grant.call(i, "repair")["state"], "done")
        self.assertEqual(self.send.call_count, 5)
        self.assertEqual(shift.active()["claims"], {"funding/"+self.key: 360*10**9})

    def test_duplicate_body_and_changed_parent(self):
        self.assertEqual(grant.call(1, "formalize")["state"], "done")
        self.body.side_effect = lambda *args: payload(1, "formalize", self.folder)
        self.assertEqual(grant.call(2, "formalize")["state"], "blocked")
        self.body.side_effect = payload
        self.source.return_value = "c"*64
        self.assertEqual(grant.call(2, "formalize")["state"], "blocked")
        self.assertEqual(grant.call(1, "formalize")["state"], "blocked")
        self.send.assert_called_once()

    def test_thirty_outstanding_slots_prevent_another_reservation(self):
        s = Store(self.folder/"trial")
        with closing(s.db):
            frozen = s.read(s.claim(grant.GRANT)["spec"])
            for i in range(30):
                op = grant.operation(i,"formalize")
                s.db.create_function("analysis_formal_operation", 0, lambda: op)
                proof = dict(request_sha256=digest(payload(i, "formalize", self.folder)), grant=self.key)
                model_calls.reserve(s, op, s.put(proof), grant.RATE,
                                    campaign=grant._campaign(s, frozen["cohort"]))
            self.assertEqual(grant.call(30, "formalize")["state"], "blocked")
            self.assertEqual(grant.call(0, "formalize")["state"], "held")
            self.assertEqual(model_calls.balance(s)["reserved_nusd"], 30*grant.RATE.bound)
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_billing_uncertainty_halts_all_branches_and_keeps_reservation(self):
        self.send.return_value = (dict(error="http", http_status=429), None, True)
        result = grant.call(0, "formalize")
        self.assertEqual((result["state"],result["http_status"]), ("held",429))
        self.assertEqual(grant.call(0, "formalize"), result)
        self.assertEqual(grant.call(0, "repair")["state"], "blocked")
        self.assertEqual(grant.call(1, "formalize")["state"], "blocked")
        self.send.assert_called_once()
        s = Store(self.folder/"trial")
        with closing(s.db):
            self.assertEqual(model_calls.balance(s)["reserved_nusd"], grant.RATE.bound)

    def test_invalid_scope_expiry_and_stop(self):
        for i, stage in ((240,"formalize"), (240,"repair"), (-1,"repair"), (True,"repair"), (0,"verify")):
            self.assertEqual(grant.call(i, stage)["state"], "blocked")
        self.body.side_effect = lambda *args: payload(*args).replace(b'"max"', b'"high"')
        self.assertEqual(grant.call(1, "formalize")["state"], "blocked")
        self.body.side_effect = payload
        (self.lab/"STOP").touch()
        self.assertEqual(grant.call(1, "formalize")["state"], "blocked")
        (self.lab/"STOP").unlink()
        self.now.return_value = 200
        self.assertEqual(grant.call(1, "formalize")["state"], "blocked")
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_changed_decision_and_caps(self):
        path = self.folder/"decision.json"
        decision = funding.read(path)
        funding.save(path, dict(decision, state="declined"))
        self.assertEqual(grant.call(0, "formalize")["state"], "blocked")
        funding.save(path, decision)
        funding.save(self.folder/"trial"/"budget.json", dict(grant._caps(), total_nusd=grant.CAP+1))
        self.assertEqual(grant.call(0, "formalize")["state"], "blocked")
        self.secret.assert_not_called()
        self.send.assert_not_called()
