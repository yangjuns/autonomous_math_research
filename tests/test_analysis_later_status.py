"""Temporary synthetic ledgers only. No live pointers, model traffic or compiler."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import budget_policy
import funding
from lab import model_calls, shift
from lab.store import Store, digest, encode
from tools import analysis_formal_grant as formal, analysis_later_status as later
from tools import analysis_stream_grant as stream


def parent():
    counters = dict(active=0, done=0, failed=0, held=0)
    return dict(**counters, propose=counters.copy(), derive=counters.copy(), verify=counters.copy(),
                spent=1, reserved=0, peak=0, at=100, calls=[], limits=None, proposers=[],
                verdicts=dict(pass_count=4, returned=0, unresolved=0, unclassified=0),
                queue=dict(ready=7, done=6, reviewable=6, reviewed=5,
                           derive_waiting=1, verify_waiting=1, stop=True))


def body(i, stage, folder):
    return encode([i, stage, folder.name])


def source(folder, i, stage):
    return f"private-source-{i}-{stage}"


def compiler(folder, src):
    return funding.read(folder / "compile" / digest(src.encode()))["receipt"]


class LaterStatus(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.enterContext(patch.object(budget_policy, "current", return_value={"name": "fixture"}))
        self.enterContext(patch("time.time", return_value=101))
        self.enterContext(patch.object(formal.astra_access, "read_key", side_effect=AssertionError))
        for grant in (formal, stream):
            for name, fn in (("body", body), ("answer", source), ("compiler_receipt", compiler)):
                self.enterContext(patch.object(grant.protocol, name, side_effect=fn))
            self.enterContext(patch.object(grant.protocol, "source", return_value="b"*64))
            self.enterContext(patch.object(grant.transport, "_request", side_effect=AssertionError))
        self.enterContext(patch.object(stream.protocol, "allow", side_effect=AssertionError))
        self.enterContext(patch.object(stream.protocol, "admit", side_effect=AssertionError))
        funding.save(self.lab/"shift-budget.json", dict(start=100, end=3000, claims={},
                                                        cap_nusd=formal.CAP + stream.CAP))
        self.stores = {}
        self.tick = 101

    def activate(self, grant):
        folder = self.lab/"funding"/grant.activate(101, 2600)
        s = self.stores[grant] = Store(folder/"trial", clock=lambda: self.tick)
        self.addCleanup(s.db.close)
        return folder

    def call(self, grant, i, stage, at, claim="完整", *, live=False, bad=False):
        self.tick = at
        s = self.stores[grant]
        folder = s.root.parent
        op = grant.operation(i, stage)
        cohort = s.read(s.claim(grant.GRANT)["spec"])["cohort"]
        trigger = "analysis_formal_operation" if grant is formal else "analysis_stream_operation"
        s.db.create_function(trigger, 0, lambda: op)
        proof = s.put(dict(request_sha256=digest(body(i, stage, folder)), grant=folder.name))
        kw = {"stage": stage} if grant is stream else {}
        model_calls.reserve(s, op, proof, grant.RATE, campaign=grant._campaign(s, cohort, **kw))
        if not live:
            self.tick += 1
            answer = dict(claim=claim, proof=source(folder, i, stage), limit="mock")
            result = dict(model=grant.RATE.model, usage=dict(cost_nusd=2000),
                          text="bad" if bad else encode(answer).decode())
            model_calls.settle(s, op, result, 2000)
        return op

    def receipt(self, folder, i, stage, at, reason="accepted", **changes):
        key = digest(source(folder, i, stage).encode())
        ok = reason == "accepted"
        rec = dict(ok=ok, reason=reason, diagnostic="", builds=2 if ok else 0,
                   axioms=[], theorem="candidate", sha256=key)
        rec.update(changes)
        path = folder/"compile"/key
        path.parent.mkdir(exist_ok=True)
        funding.save(path, dict(grant=folder.name, at=at, receipt=rec))

    def test_no_pointer_is_noop(self):
        view = parent()
        self.assertIs(later.add(view, 102), view)
        self.assertEqual(view, parent())
        self.assertIsNone(later.add(None, 102))

    def test_first_formal_seats_and_separate_costs(self):
        folder = self.activate(formal)
        self.call(formal, 119, "formalize", 106)
        self.call(formal, 120, "formalize", 108, bad=True)
        op = self.call(formal, 239, "formalize", 111, live=True)
        (folder/"timing").mkdir()
        funding.save(folder/"timing"/op, {"at": 111, "ms": 250, "state": "headers",
                    "headers_ms": 125, "limit-requests": 500, "limit-tokens": 700})
        view = parent()
        self.assertIs(later.add(view, 120), view)
        self.assertEqual([c["id"] for c in view["calls"]], ["P30-R1-F4","P01-R2-F1","P30-R5-F1"])
        self.assertEqual(view["limits"]["requests"], 500)
        self.assertEqual(view["formal"], dict(started=3, returned=1, failed=1, held=0, active=1,
             compiled=0, compile_failed=0, rebuilt=0, waiting=1, checked=0, papers=0,
             at=111, spent=4000 / 1e9, reserved=formal.RATE.bound / 1e9))
        for key in ("spent", "reserved", "active", "done", "at", "queue", "peak"):
            self.assertEqual(view[key], parent()[key])
        self.assertNotIn("private-source", str(view))
        self.assertNotIn(folder.name, str(view))
        stale = later.add(parent(), 1100)["formal"]
        self.assertEqual((stale["active"], stale["held"], stale["reserved"]),
                         (0, 1, formal.RATE.bound / 1e9))

    def test_repair_in_later_grant_replaces_failed_build(self):
        first = self.activate(formal)
        self.call(formal, 6, "formalize", 110)
        self.receipt(first, 6, "formalize", 115, "compile_error")
        self.assertEqual(later.add(parent(), 119)["formal"]["compile_failed"], 1)
        second = self.activate(stream)
        self.call(stream, 6, "repair", 120)
        self.receipt(second, 6, "repair", 124)
        snapshot = later.add(parent(), 125)
        f = snapshot["formal"]
        self.assertEqual((f["compiled"], f["rebuilt"], f["compile_failed"], f["at"]), (1, 1, 0, 124))
        self.assertEqual((f["waiting"], f["started"], f["returned"], f["checked"], f["papers"]),
                         (3, 2, 2, 0, 0))
        self.assertEqual(snapshot["calls"][-1]["id"], "P02-R1-R3")

    def test_missing_invalid_or_future_receipt_does_not_confirm_build(self):
        folder = self.activate(formal)
        self.call(formal, 0, "formalize", 106)
        for at, changes in ((106, {}), (121, {}), (118, dict(builds=1)), (118, dict(sha256="c"*64))):
            self.receipt(folder, 0, "formalize", at, **changes)
            report = later.add(parent(), 120)["formal"]
            self.assertEqual((report["compiled"], report["compile_failed"]), (0, 0))
        self.receipt(folder, 0, "formalize", 118)
        formal.protocol.compiler_receipt.side_effect = ValueError("unconfirmed")
        self.assertEqual(later.add(parent(), 120)["formal"]["compiled"], 0)

    def test_stream_inherits_handoffs_and_assigns_new_proposal_rounds(self):
        self.activate(stream)
        self.call(stream, 119, "verify", 105, "退回")
        self.call(stream, 120, "derive", 107)
        self.call(stream, 240, "propose", 109)
        self.call(stream, 240, "derive", 111)
        self.call(stream, 240, "verify", 113, "通过")
        self.call(stream, 240, "formalize", 115, live=True)
        self.call(stream, 419, "propose", 117, live=True)
        view = later.add(parent(), 119)
        self.assertEqual(set(c["id"] for c in view["calls"]), {
            "P30-R1-V4", "P01-R2-D1", "P01-R6", "P01-R6-D1", "P01-R6-V1", "P01-R6-F1", "P30-R11"})
        self.assertEqual(view["verdicts"], dict(pass_count=5, returned=1, unresolved=0, unclassified=0))
        self.assertEqual((view["active"], view["done"], view["propose"]["done"], view["peak"]), (1, 5, 1, 1))
        self.assertEqual(view["formal"]["active"], 1)
        self.assertEqual(view["formal"]["waiting"], 4)
        self.assertEqual((view["reserved"], view["spent"]), (stream.RATE.bound / 1e9, 1.00001))
        self.assertEqual(view["queue"], dict(ready=8, done=8, reviewable=8, reviewed=7,
                                             derive_waiting=0, verify_waiting=1, stop=False))
        first, last = view["proposers"]
        self.assertEqual((first["number"], first["round"], last["number"], last["round"]), (1,6,30,11))
        self.assertEqual(first["downstream"]["derive"]["done"], 1)
        self.assertEqual(first["downstream"]["verify"]["done"], 1)

    def test_excludes_denied_and_unadmitted_work_without_dispatch(self):
        folder = self.activate(stream)
        for i in (240, 241, 242):
            self.call(stream, i, "propose", 105 + 2*(i-240))
        def admitted(i, stage, folder):
            if i == 241 and stage == "derive":
                raise ValueError("no admission")
            return body(i, stage, folder)
        stream.protocol.body.side_effect = admitted
        funding.save(folder/"stream-state.json", dict(key=folder.name, stop=True, issued=[],
                                                       denied=[stream.operation(240,"derive")]))
        queue = later.add(parent(), 120)["queue"]
        self.assertEqual((queue["derive_waiting"], queue["ready"], queue["stop"]), (2, 8, True))

    def test_previous_round_children_never_move_to_current_seat(self):
        self.activate(stream)
        self.call(stream, 240, "propose", 105)
        self.call(stream, 270, "propose", 107)
        self.call(stream, 240, "derive", 109, live=True)
        self.call(stream, 270, "derive", 111, live=True)
        self.call(stream, 1, "formalize", 113, live=True)
        view = later.add(parent(), 120)
        seat, = view["proposers"]
        self.assertEqual((seat["number"], seat["round"], seat["downstream"]["derive"]["active"]), (1, 7, 1))
        self.assertEqual((view["active"], view["peak"], view["formal"]["active"]), (2, 2, 1))
        stale = later.add(parent(), 1100)
        self.assertEqual((stale["held"], stale["formal"]["held"]), (2, 1))

    def test_rejects_changed_input_invalid_grant_and_overlapping_operation_atomically(self):
        self.activate(formal)
        self.call(formal, 0, "formalize", 110)
        folder = self.activate(stream)
        self.call(stream, 240, "propose", 115)
        view = parent()
        view["calls"].append(dict(id="P01-R6"))
        old = deepcopy(view)
        self.assertIsNone(later.add(view, 125))
        self.assertEqual(view, old)
        with patch.object(stream.protocol, "body", return_value=b"changed"):
            self.assertIsNone(later.add(parent(), 125))
        decision = folder/"decision.json"
        funding.save(decision, dict(funding.read(decision), state="rejected"))
        self.assertIsNone(later.add(parent(), 125))
