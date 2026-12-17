"""No network, grant creation or live state. All ledgers and responses are synthetic."""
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
from tools import analysis_stream as stream, analysis_stream_grant as grant


class StreamTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.folder))
        self.store = Store(self.folder / "trial", clock=lambda: 100)
        self.addCleanup(self.store.db.close)
        self.now = 100
        clock = SimpleNamespace(time=lambda: self.now, monotonic=lambda: self.now)
        self.enterContext(patch.object(stream, "time", clock))
        self.stop = self.enterContext(patch.object(stream.growth_study, "_stopped", return_value=False))
        self.activate = self.enterContext(patch.object(grant, "activate", side_effect=AssertionError))
        self.call = self.enterContext(patch.object(grant, "call", side_effect=self.reply))
        self.protocol = SimpleNamespace(candidates=Mock(return_value=[]))
        self.plan = dict(expires=2000 + grant.RATE.timeout)
        self.halt = Event()
        self.state = self.folder / "stream-state.json"
        self.starts = []

    def row(self, i, stage, outcome="success"):
        op = grant.operation(i, stage)
        live = outcome == "started"
        result = grant.TRANSPORT_RESULT if outcome == "transport" else "answer"
        cost = None if live or outcome == "transport" else 1
        self.store.sql("INSERT INTO model_calls VALUES (?,?,?,?,?,?,?)",
                       (op, "input", grant.RATE.bound, None if live else result, cost,
                        None if live else self.now, 0))
        self.store.sql("INSERT INTO history(attempt,at,outcome) VALUES (?,?,'started')", (op, self.now-1))
        if live:
            self.store.sql("INSERT INTO cohort_leases VALUES (?,?,?,?)", (op, "cohort", op, self.now+1000))
        else:
            self.store.sql("INSERT INTO history(attempt,at,outcome,evidence) VALUES (?,?,?,?)",
                           (op, self.now, outcome, result))

    def reply(self, i, stage):
        self.row(i, stage)
        return {"state": "done"}

    def simulate(self, ready=None, *, steps=32):
        if ready is not None:
            self.protocol.candidates.return_value = ready

        def submit(fn, job):
            self.assertIn(grant.operation(*job), funding.read(self.state)["issued"])
            self.starts.append(self.now)
            future = Future()
            future.set_result(fn(job))
            return future

        def tick(delay):
            nonlocal steps
            self.now += delay
            steps -= 1
            if not steps:
                self.halt.set()

        with patch.object(stream, "ThreadPoolExecutor", return_value=nullcontext(SimpleNamespace(submit=submit))), \
                patch.object(self.halt, "wait", side_effect=tick):
            stream.run(self.folder, self.plan, grant, self.protocol, self.halt)
        self.activate.assert_not_called()
        return [c.args for c in self.call.call_args_list]

    def test_six_generations_advance_even_on_transport_and_invalid(self):
        self.row(240, "propose", "transport")
        self.row(270, "propose", "invalid answer")
        ready = [(i, "propose") for i in reversed(range(240, 420, 30))]
        calls = self.simulate(ready * 2 + [(240, "derive"), (270, "propose"), (119, "verify")])
        self.assertIn((119, "verify"), calls)
        self.assertEqual([i for i, stage in calls if stage == "propose"], [300, 330, 360, 390])
        self.assertNotIn((240, "derive"), calls)
        self.assertTrue(all(b-a >= 0.35-1e-9 for a, b in zip(self.starts, self.starts[1:])))

    def test_new_chain_in_order_old_catchup_without_reproposing(self):
        chain = [(241, s) for s in grant.STAGES]
        ready = chain[::-1] + [(120, "propose"), (0, "propose"), (120, "derive"), (419, "propose")]
        calls = self.simulate(ready * 2)
        self.assertEqual([j for j in calls if j[0] == 241], chain)
        self.assertEqual([j for j in calls if j[0] != 241], [(120, "derive")])

    def test_issued_denied_live_and_resumed_work_are_never_repeated(self):
        self.row(240, "propose", "started")
        funding.save(self.state, dict(key=self.folder.name, issued=[grant.operation(241, "propose")],
                                      denied=[grant.operation(242, "propose")], stop=False))
        self.call.side_effect = lambda *_: {"state": "blocked"}
        ready = [(i, "propose") for i in (240, 241, 242, 243, 270, 271, 272, 273)]
        self.assertEqual(self.simulate(ready), [(243, "propose")])
        self.assertIn(grant.operation(243, "propose"), funding.read(self.state)["denied"])
        self.halt.clear()
        self.assertEqual(self.simulate(ready), [(243, "propose")])

    def test_wait_for_missing_candidates(self):
        self.protocol.candidates.side_effect = [FileNotFoundError(), [], [(240, "propose")], []]
        self.assertEqual(self.simulate(steps=4), [(240, "propose")])
        self.assertEqual(funding.read(self.state)["denied"], [])

    def test_stage_and_combined_formal_limits(self):
        active = {(i, "formalize" if i % 2 else "repair") for i in range(30)}
        active.update((i, "verify") for i in range(30, 60))
        active.update((i, "propose") for i in range(240, 270))
        ready = [(80, s) for s in ("verify", "formalize", "repair", "derive")] + [(270, "propose")]
        self.assertEqual(stream.choose(grant, ready, active, active, set(), set(), 0)[0], (80, "derive"))
        active.update((i, "derive") for i in range(90, 120))
        self.assertIsNone(stream.choose(grant, ready, active, active, set(), set(), 0)[0])

    def test_account_for_existing_live_calls_and_max_calls(self):
        for i in range(119):
            self.row(i, "verify", "started")
        with patch.object(grant, "MAX_CALLS", 120):
            self.assertEqual(self.simulate([(240, "propose"), (241, "propose")]), [(240, "propose")])
        self.assertTrue(funding.read(self.state)["stop"])

    def test_unreserved_worker_counts_toward_capacity(self):
        for i in range(119):
            self.row(i, "derive", "started")
        self.protocol.candidates.return_value = [(240, "propose"), (241, "propose")]
        pending = Future()
        pool = SimpleNamespace(submit=Mock(return_value=pending))

        def complete(workers, **kwargs):
            self.assertEqual(list(workers), [pending])
            self.halt.set()
            pending.set_result("blocked")

        with patch.object(stream, "ThreadPoolExecutor", return_value=nullcontext(pool)), \
                patch.object(stream, "wait", side_effect=complete), patch.object(self.halt, "wait"):
            stream.run(self.folder, self.plan, grant, self.protocol, self.halt)
        pool.submit.assert_called_once()
        self.assertEqual(funding.read(self.state)["denied"], [grant.operation(240, "propose")])
        self.call.assert_not_called()

    def test_transport_releases_only_one_seat_until_halt_limit(self):
        def drop(i, stage):
            self.row(i, stage, "transport")
            return {"state": "held", "error": "transport"}
        self.call.side_effect = drop
        ready = [(i, "propose") for i in range(240, 420, 30)] + [(240, "derive")]
        self.assertEqual(self.simulate(ready), ready[:3])
        self.assertEqual(funding.read(self.state)["reason"], "ledger")

    def test_unknown_hold_stops_without_next_dispatch(self):
        self.call.side_effect = lambda *_: {"state": "held"}
        self.assertEqual(self.simulate([(240, "propose"), (241, "propose")]), [(240, "propose")])

    def test_stop_drains_real_worker(self):
        done = Event()
        self.protocol.candidates.return_value = [(240, "propose"), (241, "propose")]
        def signal(*_):
            self.halt.set()
            done.set()
            return {"state": "done"}
        self.call.side_effect = signal
        stream.run(self.folder, self.plan, grant, self.protocol, self.halt)
        self.assertTrue(done.is_set())
        self.call.assert_called_once_with(240, "propose")
        self.assertIn("drained_at", funding.read(self.state))

    def test_cutoff(self):
        self.plan["expires"] = self.now + grant.RATE.timeout + 45
        self.assertEqual(self.simulate([(240, "propose")]), [])
        self.protocol.candidates.assert_not_called()

    def test_main_requires_existing_approval_and_obeys_stop(self):
        self.enterContext(patch.object(stream.signal, "signal"))
        with self.assertRaises(FileNotFoundError):
            stream.main()
        plan = dict(start=50, expires=4000, cap=grant.CAP)
        key = digest(encode(plan))
        folder = self.folder / "funding" / key
        folder.mkdir(parents=True)
        funding.save(self.folder / grant.POINTER, key)
        funding.save(folder / "plan.json", plan)
        decision = dict(key=key, cap=grant.CAP, expires=4000, auto_start=True, time=55)
        funding.save(folder / "decision.json", dict(decision, state="declined"))
        with self.assertRaises(PermissionError):
            stream.main()
        funding.save(folder / "decision.json", dict(decision, state="approved"))
        self.stop.return_value = True
        stream.main()
        self.assertTrue(funding.read(folder / "stream-state.json")["stop"])
        self.call.assert_not_called()
        self.activate.assert_not_called()
