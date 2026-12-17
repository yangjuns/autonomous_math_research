"""Offline admission timing from signed decisions and bounded local journal rows."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from lab.store import digest, encode
from tools import engineering_review as review, hypothesis_cycle as cycle, hypothesis_review_queue as queue
from tools import study_cadence as cadence, study_receipts
from tests.test_engineering_review import cycle as period


class Intervals(TestCase):
    def test_same_cut_rounding_and_overlap_never_add_work(self):
        marks = dict(first_decision=39441, last_decision=57731, handoff=143342, registered=146824)
        row = period(gap_s=152.828, preapproval_s=149.616, approval_to_start_s=3.212,
                     to_review_s=None, approval_marks_ms=marks, other_busy_s=149.436, elapsed_s=121.04,
                     timing=dict(draft_only_s=35.512, audit_only_s=85.44, overlap_s=0, uncovered_s=.088))
        result = review.assess(300, dict(at=300, recent=[row]))
        parts = [p["seconds"] for p in result["parts"]]
        self.assertEqual(parts, [39.441, 18.29, 85.611, 3.482, 2.792, 3.212, 35.512, 85.44, .088])
        self.assertEqual(result["seconds"], 273.868)
        self.assertEqual(result["focus"], "stage_10")
        self.assertIn("149.436", result["comparison"])
        self.assertNotIn("private", str(result))

    def test_only_verified_boundaries_partition_the_gap(self):
        signed = dict(first_decision=10000, last_decision=45000)
        journal = dict(handoff=90000, registered=97000)
        for marks, expected in ((signed, 55000), (journal, 90000), ({}, 100000),
                                (dict(signed, last_decision=True), 100000),
                                (dict(signed, handoff=44000, registered=60000), 100000),
                                (dict(journal, registered=100001), 100000)):
            with self.subTest(marks=marks):
                parts = review._cycle(period(to_review_s=None, approval_marks_ms=marks))
                self.assertEqual((parts[2], sum(parts)), (expected, 130000))
        parts = review._cycle(period(approval_marks_ms=dict(signed, **journal)))
        self.assertEqual(parts[:3], [40000, 60000, 0])
        self.assertEqual(sum(parts[8:]), 0)

    def test_only_other_confirmed_spans_intersecting_the_gap_are_merged(self):
        studies = tuple(SimpleNamespace(pointer=str(i)) for i in range(4))

        def study(item, now, *, coverage):
            if item is studies[3]:
                coverage.append((202, 230))
                return 200, 202, 230, period(to_review_s=None), None
            if item is studies[2]:
                coverage.append((50, 100))
                return 45, 50, 100, {}, None
            if item is studies[1]:
                coverage.extend([(80, 130), (170, 180)])
            else:
                coverage.extend([(120, 155), (190, 240)])
            return 30, 35, None, {}, None

        with patch.object(cadence.agenda, "STUDIES", studies), patch.object(cadence, "_study", study), \
                patch.object(cadence.status.funding, "read", return_value={"reviews": []}):
            first = cadence.summary(250)["recent"][0]
        self.assertEqual(first["other_busy_s"], 75)
        self.assertEqual(first["preapproval_s"], 100)
        self.assertNotIn("approval_marks_ms", first)


class Evidence(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.multiple(cycle, ROOT=root, DECISIONS=root))
        self.enterContext(patch.object(cadence.agenda, "REGISTRY", root))
        self.enterContext(patch.object(cadence, "_boundaries", {}))
        self.journal = self.enterContext(patch.object(cadence.subprocess, "run"))
        self.prior, self.key = "a" * 64, "b" * 64
        name = "pursuit-x10-y4-example"
        candidate = dict(study=dict(name=name))
        intake = dict(candidate=candidate, preflight=dict(ok=True, preflight_only=True, cap_nusd=500,
                                                        candidate_sha256=digest(encode(candidate))))
        raw = encode(dict(intake, files=[]))
        self.path = root / ("000003-" + digest(raw) + ".json")
        self.path.write_bytes(raw)
        self.new = SimpleNamespace(name=name, manifest=digest(raw), pointer="next.json", cap=500)
        self.old = SimpleNamespace(name="pursuit-x10-y4-before", pointer="prior.json",
                                   manifest="f"*64, questions=("A", "B", "C", "D"))
        self.enterContext(patch.object(cadence.status, "_read", side_effect=lambda path:
                                       self.prior if path.name == "prior.json" else self.key))
        unit = "math-research-pursuit-example.service"
        worker = dict(_COMM="python3", _SYSTEMD_USER_UNIT=unit, _SYSTEMD_INVOCATION_ID="c"*32)
        start = (f"Started {unit} - [systemd-run] /usr/bin/python3 -B -u -m tools.hypothesis_handoff "
                 f"--prior {self.prior} --name {name} --review {'d'*64} --intake {digest(encode(intake))} --cap 500.")
        at = datetime.fromtimestamp(197.2, timezone.utc).isoformat()
        self.logs = [dict(_COMM="systemd", USER_UNIT=unit, MESSAGE=start),
                     dict(worker, MESSAGE=f"registered {self.path.name} {at}"),
                     dict(worker, MESSAGE=f"activated {self.key[:12]} 10 4")]
        for entry, stamp in zip(self.logs, [190, 197.201, 200.5]):
            entry.update(_BOOT_ID="e"*32, __REALTIME_TIMESTAMP=str(round(stamp*1e6)))

    def handoff(self, logs):
        self.journal.return_value = SimpleNamespace(stdout=b"\n".join(map(encode, reversed(logs))), stderr=b"")
        return cadence._handoff(self.new, self.prior, self.key, 100, 200, 202)

    def test_handoff_requires_one_named_order_and_one_invocation(self):
        self.assertEqual(self.handoff(self.logs), (190, 197.2))
        self.assertEqual(self.journal.call_args.args[0][0], "journalctl")
        for index, fields in ((0, dict(MESSAGE=self.logs[0]["MESSAGE"].replace(self.prior, "e"*64))),
                              (0, dict(MESSAGE=self.logs[0]["MESSAGE"].replace("--intake ", "--intake 0"))),
                              (1, dict(_SYSTEMD_INVOCATION_ID="f"*32)), (1, dict(_BOOT_ID="a"*32)),
                              (1, dict(MESSAGE=self.logs[1]["MESSAGE"].replace(self.new.manifest, "d"*64))),
                              (1, dict(__REALTIME_TIMESTAMP="201000000")),
                              (2, dict(MESSAGE="activated wrong 10 4"))):
            with self.subTest(index=index, fields=fields), patch.dict(self.logs[index], fields), \
                    self.assertRaises(ValueError):
                self.handoff(self.logs)
        with self.assertRaises(ValueError):
            self.handoff(self.logs + [self.logs[1]])
        self.path.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.handoff(self.logs)

    def test_first_question_decision_binds_skipped_suffix_and_is_independent_of_journal(self):
        draft = dict(claim="原命题已否：反例", proof="经过核对", limit="范围")
        rows = [dict(index=i, question=q, draft=draft if i == 1 else None, audit=draft if i == 1 else None,
                     draft_state="success" if i == 1 else "skipped", audit_state="success" if i == 1 else "unsent")
                for i, q in enumerate(self.old.questions, 1)]
        op = digest(encode([cadence.status.grant.GRANT, "A", "audit"]))
        call = dict(id=digest(encode([f"funding/{self.prior}/trial", op]))[:10],
                    stage=cadence.status.STAGES["audit"], state="success", end=100)
        report = dict(at=100, calls=[call], review_mode="final")
        self.enterContext(patch.object(study_receipts, "load_study", return_value=(report, rows)))
        self.enterContext(patch.object(queue, "_window", return_value=({"lane": self.old.questions}, True)))
        note = cycle.ROOT / "check.md"
        note.write_text("已核验")
        decision = dict(window=self.old.name, id="lane", action="refuted", owner="owner", reviewer="reviewer",
                        review=note.name, audit_hash=digest(note.read_bytes()), receipt_hash=digest(encode(rows)),
                        finding="已核验", next="换题", at=139.441)
        path = cycle.DECISIONS / (self.old.name + "-" + digest(encode(decision)) + ".json")
        path.write_bytes(encode(decision))
        self.journal.side_effect = OSError()
        self.assertEqual(cadence._approval_marks(self.old, self.new, 100, 200, 202, 300),
                         dict(first_decision=39441, last_decision=39441))
        self.assertIsNone(cadence._decisions(self.old, self.prior, 100, 125, 300))
        with patch.dict(rows[-1], draft_state="unsent"):
            self.assertIsNone(cadence._decisions(self.old, self.prior, 100, 200, 300))
        note.write_text("已更改")
        self.assertIsNone(cadence._decisions(self.old, self.prior, 100, 200, 300))
