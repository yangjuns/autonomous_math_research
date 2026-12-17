"""Isolated ledgers and synthetic receipts only, with no provider access."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Event
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import model_calls, shift
from lab.providers import parse
from lab.store import Store, digest, encode
from tools import analysis_grant as parent, analysis_refill_grant as grant


DONE = (dict(model=grant.RATE.model, usage={"cost_nusd": 150},
             text='{"claim":"仅供离线测试队列和回执归属的合成条目。","proof":"b","limit":"c"}'),
        150, False)


class RefillGrantTest(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(budget_policy, "current", return_value={"name": "test"}))
        self.now = self.enterContext(patch("time.time", return_value=101))
        for module in (parent, grant):
            self.enterContext(patch.object(module, "Store", lambda path: Store(path, clock=self.now)))
        self.enterContext(patch.object(parent.protocol, "plan", return_value=[f"topic {i}" for i in range(30)]))
        self.secret = self.enterContext(patch.object(grant.astra_access, "read_key", return_value="test-only"))
        self.enterContext(patch.object(grant.study, "_request", side_effect=AssertionError("wrong transport")))
        self.send = self.enterContext(patch.object(grant.transport, "_request", return_value=DONE))
        funding.save(self.lab / "shift-budget.json", dict(start=100, end=2500, claims={},
                                                          cap_nusd=parent.CAP + grant.CAP))
        self.parent_key = parent.activate(101, 2400)
        self.source = self.lab / "funding" / self.parent_key
        self.key = grant.activate(101, 2400)
        self.folder = self.lab / "funding" / self.key
        self.original = parent.Store(self.source / "trial")
        self.refill = grant.Store(self.folder / "trial")
        self.addCleanup(self.original.db.close)
        self.addCleanup(self.refill.db.close)
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def seed(self, *indices, settle=True):
        """Insert original reservations without going through either request path."""
        s = self.original
        cohort = s.read(s.claim(parent.GRANT)["spec"])["cohort"]
        for i in indices:
            op = parent.operation(i, "propose")
            s.db.create_function("analysis_questions_operation", 0, lambda: op)
            raw = parent._body(i, "propose", self.source)
            proof = s.put(dict(request_sha256=digest(raw), grant=self.parent_key))
            model_calls.reserve(s, op, proof, parent.RATE, campaign=parent._campaign(s, cohort))
            if settle:
                model_calls.settle(s, op, *DONE)

    def test_frozen_single_grant_and_unique_operations(self):
        plan = funding.read(self.folder / "plan.json")
        self.assertEqual(plan["source"], self.parent_key)
        self.assertEqual(plan["controller"], [digest(Path(module.__file__).read_bytes()) for module in
                         (grant, grant.protocol, grant.study, grant.api, grant.transport, parent.protocol)])
        self.assertEqual((plan["proposers"], plan["max_questions"], plan["workers"], plan["max_calls"]),
                         (30, 120, 120, 360))
        self.assertEqual(plan["estimate"][1], 265_420_800_000)
        self.assertEqual(shift.active()["claims"], {"funding/" + self.parent_key: 200_000_000_000,
                                                   "funding/" + self.key: 270_000_000_000})
        s = self.refill
        cohort = s.read(s.read(s.claim(grant.GRANT)["spec"])["cohort"])
        self.assertEqual(cohort["purpose"], model_calls.INDEPENDENT_BATCH)
        self.assertEqual(len({p["plan"] for p in cohort["plans"]}), 120)
        ids = {grant.operation(i, stage) for stage in grant.STAGES for i in range(120)}
        self.assertEqual(len(ids), 360)
        self.assertTrue(ids.isdisjoint(parent.operation(i, stage) for stage in grant.STAGES
                                       for i in range(30 if stage == "propose" else 120)))
        (self.lab / grant.POINTER).unlink()
        with self.assertRaises(PermissionError):
            grant.activate(101, 2400)

    def test_full_source_and_released_seat(self):
        self.seed(*range(30), settle=False)
        with patch.object(grant.protocol, "allow", return_value=True):
            self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        self.secret.assert_not_called()
        model_calls.settle(self.original, parent.operation(0, "propose"), *DONE)
        self.assertTrue(grant.protocol.allow(self.folder, 0, "propose"))
        pending, release = Event(), Event()

        def send(*args):
            pending.set()
            self.assertTrue(release.wait(5))
            return DONE

        self.send.side_effect = send
        with ThreadPoolExecutor(1) as pool:
            started = pool.submit(grant.call, 0, "propose")
            try:
                self.assertTrue(pending.wait(5))
                # Ignore scheduler filtering. The combined 29+1 cap must still hold.
                with patch.object(grant.protocol, "allow", return_value=True):
                    self.assertEqual(grant.call(1, "propose")["state"], "blocked")
            finally:
                release.set()
            self.assertEqual(started.result()["state"], "done")
        self.send.assert_called_once()

    def test_expired_parent_does_not_block_or_refund(self):
        self.seed(1)
        self.seed(0, 2, settle=False)
        model_calls.settle(self.original, parent.operation(2, "propose"), {"error": "timeout"}, None, True)
        before = model_calls.balance(self.original)
        self.assertEqual(before["reserved_nusd"], 2 * parent.RATE.bound)
        self.assertFalse(grant.protocol.allow(self.folder, 0, "propose"))
        self.assertFalse(grant.protocol.allow(self.folder, 2, "propose"))
        self.now.return_value += parent.RATE.timeout
        self.assertTrue(grant.protocol.allow(self.folder, 0, "propose"))
        self.assertTrue(grant.protocol.allow(self.folder, 2, "propose"))
        self.assertEqual(grant.call(1, "propose")["state"], "done")
        self.assertEqual(model_calls.balance(self.original), before)
        self.send.assert_called_once()

    def test_three_stages_and_verified_replay(self):
        self.seed(0)
        self.assertFalse(grant.protocol.allow(self.folder, 30, "propose"))
        self.assertEqual(grant.call(0, "derive")["state"], "blocked")
        self.assertEqual(grant.call(0, "verify")["state"], "blocked")
        for stage in grant.STAGES:
            self.assertTrue(grant.protocol.allow(self.folder, 0, stage))
            result = grant.call(0, stage)
            self.assertEqual(result["state"], "done")
            self.assertEqual(grant.call(0, stage), result)
            raw, _, folder, task_id = self.send.call_args.args
            self.assertIs(parse(raw)["stream"], True)
            self.assertEqual((folder, task_id), (self.folder, grant.operation(0, stage)))
        self.assertTrue(grant.protocol.allow(self.folder, 30, "propose"))
        self.assertEqual(self.send.call_count, 3)
        self.assertEqual(model_calls.balance(self.refill)["spent_nusd"], 450)

    def test_duplicate_input_rejected_even_for_failed_predecessor(self):
        self.seed(0, 1)
        self.seed(2, settle=False)
        model_calls.settle(self.original, parent.operation(2, "propose"), {"error": "failed"}, 30)
        old = encode(dict(parse(parent._body(2, "propose", self.source)), stream=True))
        with patch.object(grant.protocol, "body", return_value=old):
            self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        self.secret.assert_not_called()
        self.assertEqual(grant.call(0, "propose")["state"], "done")
        with patch.object(grant.protocol, "body", return_value=grant._body(0, "propose", self.folder)):
            self.assertEqual(grant.call(1, "propose")["state"], "blocked")
        self.send.assert_called_once()

    def test_independent_parallelism_and_racing_duplicate(self):
        self.seed(0, 1, 2)
        gate = Barrier(2, timeout=5)

        def send(*args):
            gate.wait()
            return DONE

        self.send.side_effect = send
        with ThreadPoolExecutor(4) as pool:
            replies = list(pool.map(lambda i: grant.call(i, "propose"), [0, 1]))
            self.assertEqual([r["state"] for r in replies], ["done", "done"])
            self.send.side_effect = None
            replies = list(pool.map(lambda i: grant.call(i, "propose"), [2] * 4))
        self.assertIn("done", {r["state"] for r in replies})
        self.assertEqual(self.send.call_count, 3)
        self.assertEqual(self.secret.call_count, 3)

    def test_blocked_seat_and_distinct_successive_proposals(self):
        self.seed(0)
        self.assertEqual(grant.call(1, "propose")["state"], "blocked")
        self.assertEqual(grant.call(30, "propose")["state"], "blocked")
        self.secret.assert_not_called()
        for i in range(0, 120, 30):
            self.assertEqual(grant.call(i, "propose")["state"], "done")
        self.assertEqual(len({call.args[0] for call in self.send.call_args_list}), 4)
        self.assertTrue(grant.protocol.allow(self.folder, 0, "derive"))
        # All mocked answers contain the same claim. Only the first may advance.
        for i in (30, 60, 90):
            self.assertFalse(grant.protocol.allow(self.folder, i, "derive"))
            self.assertEqual(grant.call(i, "derive")["state"], "blocked")
        self.assertEqual(self.send.call_count, 4)

    def test_failed_payment_verification_cannot_reopen_the_call(self):
        self.seed(0, 1)
        self.send.side_effect = TimeoutError()
        self.assertEqual(grant.call(0, "propose")["state"], "held")
        self.assertEqual(grant.call(0, "propose")["state"], "held")
        self.assertEqual(grant.call(1, "propose")["state"], "blocked")
        self.send.assert_called_once()

    def test_breach_holds_and_halts_new_batch(self):
        self.seed(0, 1)
        self.send.return_value = (dict(error="http", http_status=429), None, True)
        first = grant.call(0, "propose")
        self.assertEqual((first["state"], first["http_status"]), ("held", 429))
        self.assertEqual(grant.call(0, "propose"), first)
        self.assertEqual(grant.call(1, "propose")["state"], "blocked")
        self.assertEqual(model_calls.balance(self.refill)["reserved_nusd"], grant.RATE.bound)
        self.send.assert_called_once()

    def test_stop_source_change_and_budget_tampering(self):
        self.seed(0)
        funding.save(self.lab / parent.POINTER, "a" * 64)
        self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        funding.save(self.lab / parent.POINTER, self.parent_key)
        budget = self.folder / "trial" / "budget.json"
        funding.save(budget, dict(grant._caps(), total_nusd=grant.CAP + 1))
        self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        funding.save(budget, grant._caps())
        (self.lab / "STOP").touch()
        self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        self.secret.assert_not_called()
        self.send.assert_not_called()

    def test_invalid_requests_and_expiry(self):
        self.seed(0)
        for i, stage in ((120, "propose"), (120, "derive"), (-1, "verify"), (True, "propose"), (0, "other")):
            self.assertEqual(grant.call(i, stage)["state"], "blocked")
        bad = grant._body(0, "propose", self.folder).replace(b'"max"', b'"high"')
        with patch.object(grant.protocol, "body", return_value=bad):
            self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        self.now.return_value = 2400
        self.assertEqual(grant.call(0, "propose")["state"], "blocked")
        self.secret.assert_not_called()
        self.send.assert_not_called()
