"""Offline preflight. All files and pointers live in a throwaway project."""
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import separation as grant, separation_status as status, study_preflight as check


def candidate(*questions):
    return dict(
        study=dict(name="private-example", title="private title", context="private context JSON",
                   questions=list(questions), basis="private basis", cap=len(questions) * 1_500_000_000),
        gates=[dict(evidence="private evidence", decision="private decision", stop="private stop")
               for _ in questions])


class StudyPreflight(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(check, "ROOT", self.root))
        self.enterContext(patch.object(shift, "LAB", self.root / ".lab"))
        shift.LAB.mkdir()
        for target in ("socket.create_connection", "http.client.HTTPSConnection", "sqlite3.connect",
                       "tools.astra_access.read_key", "tools.analysis_stream_transport._request",
                       "tools.separation.activate", "tools.separation.call", "budget_policy.receipt",
                       "lab.shift.active", "lab.shift.claim", "funding.save"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def cli(self, filename, success=False):
        stream = StringIO()
        with redirect_stdout(stream):
            self.assertEqual(check.main([str(filename)]), 0 if success else 1)
        self.assertNotIn("private", stream.getvalue())
        result = parse(stream.getvalue())
        self.assertIs(result["ok"], success)
        self.assertIs(result["preflight_only"], True)
        return result

    def test_active_prior_blocks_dispatch_but_not_offline_preparation(self):
        old = shift.LAB / "separation-certificates.json"
        old.write_bytes(encode("private-key"))
        state = dict(active=1, held=0, reviews=9, total=10, failed=0, inadmissible=0)
        original = check.agenda.STUDIES
        data = candidate("private A", "private B", "private C")
        path = self.root / "candidate.json"
        path.write_bytes(encode(data))
        before = {p: p.read_bytes() for p in self.root.rglob("*.json")}
        with patch.object(status, "_report", return_value=state) as report:
            with self.assertRaises(PermissionError):
                grant._check_prior(shift.LAB / "funding")
            report.reset_mock()
            self.assertEqual(self.cli(path.name, True), check.preflight(data))
            report.assert_not_called()
            with self.assertRaises(PermissionError):
                grant._check_prior(shift.LAB / "funding")
        self.assertIs(check.agenda.STUDIES, original)
        self.assertIs(check.protocol.STUDIES, original)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_costs_scope_and_canonical_digest_include_gates(self):
        data = candidate("private A")
        report = check.preflight(data)
        self.assertNotIn("private", str(report))
        self.assertEqual((report["questions"], report["max_calls"]), (1, 2))
        self.assertEqual((report["model"], report["reasoning_effort"]), ("gpt-6.3-astra", "max"))
        self.assertEqual((report["estimate_nusd"], report["bound_nusd"], report["cap_nusd"]),
                         (496_000_000, 2 * grant.RATE.bound, 1_500_000_000))
        self.assertEqual(report["candidate_sha256"], digest(encode(data)))
        self.assertEqual(check.preflight(dict(reversed(data.items()))), report)
        data["gates"][0]["stop"] += "!"
        self.assertNotEqual(check.preflight(data)["candidate_sha256"], report["candidate_sha256"])
        self.assertEqual(check.preflight(data)["peak_draft_bytes"], report["peak_draft_bytes"])

    def test_cap_requires_positive_integer_covering_both_calls_below_exclusive_limit(self):
        data = candidate("private A")
        lower = 2 * grant.RATE.bound
        upper = check.budget_policy.LIMIT_USD * 10**9
        for cap in (True, 0, -1, None, "1500000000", float(lower), lower - 1, upper, upper + 1):
            data["study"]["cap"] = cap
            with self.subTest(cap=cap), self.assertRaisesRegex(ValueError, "invalid_cap"):
                check.preflight(data)
        for cap in (lower, upper - 1):
            data["study"]["cap"] = cap
            self.assertEqual(check.preflight(data)["cap_nusd"], cap)

    def test_rejects_missing_extra_empty_and_private_fields(self):
        data = candidate("private A")
        s, g = data["study"], data["gates"][0]
        for bad in (None, {}, candidate(), dict(data, extra="private"),
                    dict(data, study=dict(s, reasoning_effort="low")),
                    dict(data, study=dict(s, questions="private")),
                    dict(data, study=dict(s, context="Bearer private-token")),
                    dict(data, study=dict(s, title="  ")), dict(data, gates=[]),
                    dict(data, gates=[g, g]), dict(data, gates=[{}]), dict(data, gates=[dict(g, raw=1)]),
                    candidate(""), candidate("?！"), candidate(1), candidate('{"api_key": "private"}'),
                    candidate("\u200b"), *(dict(data, gates=[dict(g, **{k:"\t "})]) for k in g)):
            with self.subTest(bad=type(bad)), self.assertRaises(check.InvalidCandidate):
                check.preflight(bad)

    def test_history_and_same_batch_dedup_preserves_math(self):
        for old in (check.protocol.TOPICS[0], check.protocol.CERTIFICATES[-1],
                    check.protocol.INDEPENDENT[-1], *(s.questions[0] for s in check.agenda.STUDIES)):
            for q in (old, "\n" + old.replace("。", "!").replace("，", " ") + " ？"):
                with self.assertRaisesRegex(ValueError, "historical_question_1"):
                    check.preflight(candidate(q))
        for q in ("甲，乙。", " 甲,乙?", "甲\t乙！"):
            with self.assertRaisesRegex(ValueError, "duplicate_question_2"):
                check.preflight(candidate("甲，乙。", q))
        self.assertEqual(check.preflight(candidate("n²", "n2", "a≤b", "a<b", "1.2", "12"))["questions"], 6)

    def test_pointer_name_and_abandoned_lock(self):
        data = candidate("private A")
        for name in ("../other", "a.b", "a/b", "A", "-a", "a--b", "a" * 255, "next",
                     "certificates", "independent", *(s.name for s in check.agenda.STUDIES)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check.preflight(dict(data, study=dict(data["study"], name=name)))
        pointer = shift.LAB / "separation-private-example.json"
        pointer.symlink_to(self.root / "missing")
        with self.assertRaisesRegex(ValueError, "used_name_or_pointer"):
            check.preflight(data)
        pointer.unlink()
        folder = shift.LAB / "funding" / "old"
        folder.mkdir(parents=True)
        (folder / pointer.with_suffix(".lock").name).touch()
        with self.assertRaisesRegex(ValueError, "used_name_or_pointer"):
            check.preflight(data)

    def test_pending_size_does_not_depend_on_active_window(self):
        standard = next(s for s in check.agenda.STUDIES if check.protocol.pursuit.config(s))
        data = candidate('pending "escaped" question')
        data["study"]["name"] = "pursuit-x10-y4-pending"
        with patch.object(check.agenda, "CURRENT", check.agenda.NORMALIZATION):
            pending = check._study(data)
            for draft in (None, dict(claim="a", proof="b", limit="c")):
                envelope = parse(check.protocol.body(standard.questions[0], draft))
                prompt = parse(envelope["input"])
                envelope["instructions"] = pending.context
                envelope["input"] = encode(dict(prompt, question=pending.questions[0])).decode()
                self.assertEqual(check._peak_bytes(pending, draft), len(encode(envelope)))

    def test_matches_protocol_for_both_stages_checks_escaped_bytes_and_model(self):
        for study in check.agenda.STUDIES:
            # Only conclusive drafts may be audited at every position.
            claim = "原命题已证：甲" if check.protocol.pursuit.final_review(study) else "甲"
            for draft in (None, dict(claim=claim, proof='乙"\\', limit="丙")):
                self.assertEqual(check._peak_bytes(study, draft),
                                 max(len(check.protocol.body(q, draft)) for q in study.questions))
        data = candidate("private A")
        report = check.preflight(data)
        self.assertEqual(report["input_limit_bytes"], grant.RATE.input_limit - 1024)
        self.assertTrue(report["audit_sample_600_cjk_fits"])
        data["study"]["context"] += "字" * 1900
        self.assertFalse(check.preflight(data)["audit_sample_600_cjk_fits"])
        with self.assertRaisesRegex(ValueError, "draft_too_large"):
            check.preflight(candidate('"' * 2000))
        data["study"]["context"] = "a" * (report["input_limit_bytes"] - report["peak_draft_bytes"])
        with self.assertRaisesRegex(ValueError, "audit_too_large"):
            check.preflight(data)
        with patch.object(check.protocol, "RATE", replace(grant.RATE, model="other")):
            with self.assertRaisesRegex(ValueError, "invalid_model"):
                check.preflight(candidate("private A"))
        body = parse(check.protocol.body(check.agenda.CURRENT.questions[0], None))
        body["reasoning"] = {"effort":"low"}
        with patch.object(check.protocol, "body", return_value=encode(body)):
            with self.assertRaisesRegex(ValueError, "invalid_protocol"):
                check.preflight(candidate("private A"))

    def test_cli_requires_in_project_regular_json_and_reports_no_private_content(self):
        folder = self.root / "inputs"
        folder.mkdir()
        path = folder / "input.json"
        path.write_bytes(encode(candidate("private A")))
        self.cli(path, True)
        (self.root / "alias").symlink_to(folder, target_is_directory=True)
        (self.root / "link.json").symlink_to(path)
        os.mkfifo(self.root / "pipe.json")
        for filename in ("alias/input.json", "link.json", "pipe.json", "inputs/../inputs/input.json",
                         self.root.parent / "private.json", "missing.json", "input.py"):
            self.cli(filename)
        with patch.object(check, "MAX_FILE_BYTES", 12):
            self.cli(path)
        for raw in (b'{"study":"private","study":1}', b'{"private":NaN}', b'private',
                    encode(candidate("private A", "private A"))):
            path.write_bytes(raw)
            self.cli(path)


if __name__ == "__main__":
    unittest.main()
