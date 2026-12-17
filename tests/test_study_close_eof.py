"""Offline checks for the five-draft stop. No live grant, ledger or retirement files."""
import fcntl
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from lab import shift
from lab.store import digest, encode
from tools import hypothesis_pool as pool, separation_status as status, study_close as close


class ReviewedEOF(unittest.TestCase):
    def setUp(self):
        lab = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", lab))
        self.enterContext(patch.object(pool, "POOL", lab / "pool"))
        self.key = "a" * 64
        self.pointer = lab / close._EOF_POINTER
        self.root = lab / "funding" / self.key / "trial"
        self.timing = self.root.parent / "timing"
        self.timing.mkdir(parents=True)
        (lab / "funding" / "lock").touch()
        self.lock = self.root.parent / self.pointer.with_suffix(".lock").name
        self.lock.touch()
        pool.POOL.mkdir()
        self.owner = pool.POOL / self.key
        self.owner.write_bytes(self.pointer.name.encode())
        self.decision = dict(key=self.key, cap=18750000000)
        questions = [str(i) for i in range(20)]
        self.plan = dict(questions=questions, rejection_policy=status.grant.ISOLATION,
                         bound=737280000, review_mode="final")
        self.rows, self.results = {}, {}
        for i, tokens in zip((0, 4, 8, 12, 16), (514, 505, None, 522, 515)):
            op = digest(encode([status.grant.GRANT, questions[i], "draft"]))
            trace = dict(at=1000 + i, ms=20000, sent_ms=100, headers_ms=200, status=200)
            if tokens is None:
                self.op = op
                cost = None
                trace.update(state="connection_or_protocol_error", reason="eof")
                response = dict(error="transport")
            else:
                trace.update(state="response.incomplete", terminal="response.incomplete",
                             incomplete_reason="max_output_tokens")
                cost = 8000 * tokens + 40000 * 16384
                response = dict(error="invalid answer", model=status.RATE.model,
                                usage=dict(input_tokens=tokens, output_tokens=16384, cached_tokens=0,
                                           cache_write_tokens=0, cost_nusd=cost))
            trace["trace"] = [[100, "sent"], [200, "headers"], [20000, trace["state"]]]
            (self.timing / op).write_bytes(encode(trace))
            result = digest(encode(response))
            self.results[result] = response
            self.rows[op] = dict(assigned=1, matched=1, terminal=i+1, result=result, evidence=result,
                                 inputs=str(i), bound=self.plan["bound"], expiry=None, cohort=None, plan=None,
                                 start=1000+i, settled=1021+i, finished=1021+i, breach=int(cost is None),
                                 cost=cost, outcome=response["error"])
        self.report = dict(state="stopped", held=1, active=0, rejected=0, skipped=0, inadmissible=0,
                           total=20, drafts=0, reviews=0, intermediate=0, failed=4, spent=2.637888,
                           reserved=0.73728, calls=[dict(confirmed_span=True) for _ in range(5)])
        retired = MagicMock()
        retired.resolve.return_value = retired
        self.record = retired.__truediv__.return_value
        self.record.is_file.return_value = False
        self.enterContext(patch.multiple(close, RETIRED=retired, POOL_ADMISSION=None, _EOF_KEY=self.key,
                                         _EOF_OP=self.op, _EOF_DECISION=digest(encode(self.decision)),
                                         _EOF_TRACE=digest((self.timing / self.op).read_bytes()),
                                         _EOF_CUT=self.cut()))
        read = status._read

        def read_test(path):
            if path == self.pointer:
                return self.key
            if path is self.record:
                return self.details
            return read(path)

        self.enterContext(patch.object(status, "_read", side_effect=read_test))
        self.enterContext(patch.object(status, "_pointer", return_value=self.pointer))
        self.enterContext(patch.object(status, "_approval", return_value=(self.root, self.plan, self.decision)))
        self.enterContext(patch.object(status, "_ledger", return_value=(self.rows, 0, None, None)))
        self.enterContext(patch.object(status, "_report", return_value=self.report))
        self.enterContext(patch.object(status, "_funded", return_value=True))
        self.enterContext(patch.object(status.study, "_stopped", return_value=False))
        self.enterContext(patch.object(status.analysis_status, "_object",
                                       side_effect=lambda root, key: self.results[key]))
        db = self.enterContext(patch.object(status.review_integrity, "_ledger"))
        self.counts = {"history": 10, "research_attempts": 5}

        def execute(sql):
            response = MagicMock()
            response.fetchone.return_value = next(((v,) for k, v in self.counts.items() if k in sql), None)
            response.fetchall.return_value = [(None, None)]
            return response

        db.return_value.__enter__.return_value.execute.side_effect = execute

    def cut(self):
        return digest(encode([[row, digest((self.timing / op).read_bytes())]
                              for op, row in sorted(self.rows.items())]))

    def evidence(self):
        return close._eof_evidence(self.pointer, self.key, 1200)

    def test_held_cannot_be_paid_or_force_reopened(self):
        info = self.evidence()
        self.assertEqual((info["dispatched"], info["failed"], info["held"]), (5, 4, 1))
        self.assertEqual((info["spent_nusd"], info["retained_nusd"]), (2637888000, 737280000))
        self.assertIsNone(info["cost_nusd"])
        for flag in ("charge_verified", "upper_bound_verified", "provider_terminal_observed", "allow_resume"):
            self.assertIs(info[flag], False)
        with patch.object(close, "POOL_ADMISSION", 10), self.assertRaises(PermissionError):
            close.checked_prior(self.pointer, 1200)
        with patch.object(status, "_read", return_value="b"*64), self.assertRaises(PermissionError):
            close.checked_prior(self.pointer, 1200)
        with patch.object(status, "_read", return_value=self.key), self.assertRaises(PermissionError):
            close.checked_prior(shift.LAB / "another.json", 1200)
        with self.assertRaises(PermissionError):
            close._usage_evidence(self.pointer, self.key, 1200)

    def test_missing_terminal_required_even_if_new_trace_hashes_match(self):
        path = self.timing / self.op
        data = status._read(path)
        for changes in (dict(reason="timeout"), dict(terminal="response.incomplete"),
                        dict(usage={}), dict(error_code="invalid_prompt")):
            path.write_bytes(encode(dict(data, **changes)))
            with patch.multiple(close, _EOF_TRACE=digest(path.read_bytes()), _EOF_CUT=self.cut()):
                with self.subTest(changes=changes), self.assertRaises(PermissionError):
                    self.evidence()

    def test_partial_or_changed_ledger_is_not_final(self):
        for state in (dict(active=1), dict(held=2), dict(failed=3), dict(reserved=0), dict(spent=0)):
            with self.subTest(state=state), patch.dict(self.report, state), self.assertRaises(PermissionError):
                self.evidence()
        with patch.dict(self.counts, cohort_leases=1), self.assertRaises(PermissionError):
            self.evidence()
        with patch.dict(self.counts, history=11), self.assertRaises(PermissionError):
            self.evidence()
        with patch.dict(self.rows[self.op], cost=0), self.assertRaises(PermissionError):
            self.evidence()
        with patch.dict(self.rows[self.op], finished=1150), self.assertRaises(PermissionError):
            self.evidence()
        paid = next(r for r in self.rows.values() if r["cost"])
        with patch.dict(self.results[paid["result"]]["usage"], output_tokens=16383):
            with self.assertRaises(ValueError):
                self.evidence()
        self.rows.pop(self.op)
        with self.assertRaises(PermissionError):
            self.evidence()

    def test_manual_only_exact_args_no_live_controller_or_repeat(self):
        args = self.key, self.op, close._EOF_CUT
        for i in range(3):
            with self.subTest(i=i), self.assertRaises(PermissionError):
                close.retire_eof(*args[:i], "0"*64, *args[i+1:])
        with patch.object(close, "POOL_ADMISSION", 10), self.assertRaises(PermissionError):
            close.retire_eof(*args)
        with patch.object(status.study, "_stopped", return_value=True), self.assertRaises(PermissionError):
            close.retire_eof(*args)
        for path in (self.lock, self.owner):
            with path.open("rb") as fd:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BlockingIOError):
                    close.retire_eof(*args)
        with patch("os.path.lexists", return_value=True), self.assertRaises(PermissionError):
            close.retire_eof(*args)
        self.record.open.assert_not_called()

    def test_only_canonical_record_bound_to_complete_evidence(self):
        self.details = dict(at=1100, decision="retire_eof", evidence=self.evidence())
        self.record.is_file.return_value = True
        self.record.read_bytes.side_effect = lambda: encode(self.details)
        close.checked_prior(self.pointer, 1200)
        for data in (dict(at=1010), dict(at=1300), dict(decision="retire_usage"),
                     dict(evidence=dict(self.details["evidence"], retained_nusd=0))):
            with patch.dict(self.details, data), self.assertRaises(PermissionError):
                close.checked_prior(self.pointer, 1200)
        with patch.object(pool, "_owner", return_value=123), self.assertRaises(PermissionError):
            close.checked_prior(self.pointer, 1200)
        self.record.open.assert_not_called()
