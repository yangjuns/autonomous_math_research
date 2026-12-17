"""Offline scheduler regressions: synthetic ledgers, no grant activation or provider."""
from concurrent.futures import Future
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import funding
from lab import shift
from lab.store import Store, digest, encode
from tools import analysis_refill as refill


class RefillTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = Store(self.folder / "trial", clock=lambda: 100)
        self.addCleanup(self.store.db.close)
        self.clock = self.enterContext(patch.object(refill, "time", SimpleNamespace(time=lambda: 100)))
        self.stop = self.enterContext(patch.object(refill.growth_study, "_stopped", return_value=False))
        self.parent = dict(active=0, proposers=[dict(number=i, state="done") for i in range(1, 31)])
        self.summary = self.enterContext(patch.object(refill.analysis_status, "summary", return_value=self.parent))
        self.grant = SimpleNamespace(operation=lambda i, stage: f"{i}-{stage}",
                                     RATE=SimpleNamespace(timeout=40, bound=10), WORKERS=120, MAX_CALLS=360,
                                     call=Mock(side_effect=self.reply))
        self.protocol = SimpleNamespace(allow=Mock(return_value=True))
        self.plan = dict(expires=300)
        self.halt = Event()
        self.state = self.folder / "refill-state.json"

    def row(self, i, stage, *, active=False, held=False, breach=0, start=95):
        op = self.grant.operation(i, stage)
        self.store.sql("INSERT INTO model_calls VALUES (?,?,?,?,?,?,?)",
                       (op, "input", 10, None if active else "result", None if active or held else 1,
                        None if active else 99, breach))
        self.store.sql("INSERT INTO history(attempt,at,outcome) VALUES (?,?,'started')", (op, start))
        if active:
            self.store.sql("INSERT INTO cohort_leases VALUES (?,?,?,?)", (op, "cohort", "slot", start+70))

    def reply(self, i, stage):
        self.row(i, stage)
        return dict(state="done")

    def run_once(self, *, cycles=10):
        def submit(fn, *args):
            future = Future()
            future.set_result(fn(*args))
            return future

        def wait(delay):
            nonlocal cycles
            self.assertEqual(delay, refill.POLL)
            cycles -= 1
            if not cycles:
                self.halt.set()

        pool = SimpleNamespace(submit=submit)
        with patch.object(refill, "ThreadPoolExecutor", return_value=nullcontext(pool)), \
                patch.object(self.halt, "wait", side_effect=wait):
            refill.run(self.folder, self.plan, self.grant, self.protocol, self.halt)

    def test_original_holds_only_release_at_deadline(self):
        self.parent["proposers"] = [
            dict(number=1, state="done"), dict(number=2, state="failed"),
            dict(number=3, state="held", start=60), dict(number=4, state="held", start=61),
            dict(number=5, state="expired", start=53), dict(number=6, state="active", start=55),
            dict(number=7, state="held"), dict(number=8, state="expired", start=99)]
        self.assertEqual(refill.released(self.parent, 100, 40), {0, 1, 2, 4})
        self.run_once(cycles=1)
        self.assertEqual([x.args for x in self.grant.call.call_args_list],
                         [(i, "propose") for i in (0, 1, 2, 4)])
        self.summary.assert_called_once_with(100, parent_only=True)

    def test_all_four_generations_pipeline_concurrently_without_duplicates(self):
        self.run_once()
        calls = [x.args for x in self.grant.call.call_args_list]
        self.assertEqual(len(calls), 360)
        self.assertEqual(len(set(calls)), 360)
        self.assertEqual(self.protocol.allow.call_count, 360)
        self.assertEqual(calls[:30], [(i, "propose") for i in range(30)])
        self.assertLess(calls.index((30, "propose")), calls.index((0, "verify")))
        for i in range(120):
            self.assertLess(calls.index((i, "propose")), calls.index((i, "derive")))
            self.assertLess(calls.index((i, "derive")), calls.index((i, "verify")))
        self.assertEqual(funding.read(self.state)["reason"], "finished")
        self.run_once()
        self.assertEqual(self.grant.call.call_count, 360)

    def test_reclaimed_capacity_and_missing_receipts_never_replayed(self):
        self.row(0, "propose", active=True)
        self.row(1, "propose")
        self.row(1, "derive", active=True)
        self.parent["active"] = 117
        self.run_once(cycles=1)
        self.protocol.allow.assert_called_once_with(self.folder, 31, "propose")
        self.grant.call.assert_called_once_with(31, "propose")

    def test_denials_and_interrupted_handoffs_are_permanent(self):
        self.parent["proposers"] = self.parent["proposers"][:3]
        funding.save(self.state, dict(key=self.folder.name, issued=["0-propose"], denied=["1-propose"], stop=False))
        self.protocol.allow.return_value = False
        self.run_once(cycles=3)
        self.protocol.allow.assert_called_once_with(self.folder, 2, "propose")
        self.grant.call.assert_not_called()
        self.assertCountEqual(funding.read(self.state)["denied"], ["1-propose", "2-propose"])

    def test_only_settled_predecessors_reach_protocol(self):
        self.row(0, "propose")
        self.row(0, "derive")
        self.row(1, "propose", active=True)
        self.parent["proposers"] = self.parent["proposers"][:2]
        self.grant.call.side_effect = lambda *_: {"state": "blocked"}
        self.run_once(cycles=3)
        self.assertEqual([x.args for x in self.grant.call.call_args_list], [(30, "propose"), (0, "verify")])
        self.assertCountEqual(funding.read(self.state)["denied"], ["30-propose", "0-verify"])

    def test_held_breach_or_expired_refill_stops_before_admission(self):
        for case in [dict(held=True), dict(breach=1), dict(active=True, start=60)]:
            with self.subTest(case=case):
                self.row(0, "propose", **case)
                self.run_once()
                self.assertEqual(funding.read(self.state)["reason"], "ledger")
                self.assertTrue(funding.read(self.state)["stop"])
                self.state.unlink()
                for table in ("history", "cohort_leases", "model_calls"):
                    self.store.sql("DELETE FROM " + table)
        self.protocol.allow.assert_not_called()
        self.grant.call.assert_not_called()

    def test_worker_hold_interrupts_the_same_wave(self):
        self.grant.call.side_effect = lambda *_: {"state": "held"}
        self.run_once()
        self.grant.call.assert_called_once_with(0, "propose")
        self.assertTrue(funding.read(self.state)["stop"])

    def test_signal_stops_dispatch_and_waits_for_worker_exit(self):
        done = Event()

        def dispatch(*args):
            self.halt.set()
            self.assertTrue(self.halt.wait(1))
            done.set()
            return {"state": "done"}

        self.grant.call.side_effect = dispatch
        refill.run(self.folder, self.plan, self.grant, self.protocol, self.halt)
        self.assertTrue(done.is_set())
        self.assertIn("drained_at", funding.read(self.state))
        self.assertTrue(funding.read(self.state)["stop"])

    def test_cutoff_and_missing_parent_do_not_dispatch(self):
        self.summary.return_value = None
        self.run_once(cycles=2)
        self.state.unlink()
        self.halt.clear()
        self.plan["expires"] = 185
        self.run_once()
        self.protocol.allow.assert_not_called()
        self.grant.call.assert_not_called()

    def test_service_uses_only_existing_approved_pointer(self):
        from tools import analysis_refill_grant as grant

        lab = self.folder
        self.enterContext(patch.object(shift, "LAB", lab))
        self.enterContext(patch.object(refill.signal, "signal"))
        activate = self.enterContext(patch.object(grant, "activate", side_effect=AssertionError))
        call = self.enterContext(patch.object(grant, "call", side_effect=AssertionError))
        with self.assertRaises(FileNotFoundError):
            refill.main()
        plan = dict(start=50, expires=4000, cap=grant.CAP)
        key = digest(encode(plan))
        folder = lab / "funding" / key
        folder.mkdir(parents=True)
        funding.save(lab / grant.POINTER, key)
        funding.save(folder / "plan.json", plan)
        decision = dict(key=key, cap=grant.CAP, expires=4000, auto_start=True, time=55)
        funding.save(folder / "decision.json", dict(decision, state="declined"))
        with self.assertRaises(PermissionError):
            refill.main()
        funding.save(folder / "decision.json", dict(decision, state="approved"))
        self.stop.return_value = True
        refill.main()
        self.assertTrue(funding.read(folder / "refill-state.json")["stop"])
        self.stop.return_value = False
        refill.main()
        activate.assert_not_called()
        call.assert_not_called()
        self.summary.assert_not_called()
