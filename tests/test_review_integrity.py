"""Synthetic evidence only. No live grant, archive, credential or external request."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lab import shift
from lab.store import digest, encode
from tools import astra_budget, astra_check, review_integrity, strong_office as office


class ReviewIntegrityTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        for module, name in ((astra_budget, "call"), (astra_budget, "_request"),
                             (astra_check, "main"), (office.strong_budget, "call"),
                             (office, "finish")):
            self.enterContext(patch.object(module, name, side_effect=AssertionError("not read-only")))
        self.folder = self.lab / "funding" / digest(b"test grant")
        self.astra = self.lab / "funding" / digest(b"test control")
        self.ref = "projection-0"
        topic, _, author, reviewer, *_ = next(c for c in office.CASES if c[0] == "projection")
        self.archive = dict(at=12, sessions=[
            dict(id="resident/" + office.task_id(topic, 0, stage) + "/" + who,
                 state="done", start=t, end=t+2, report=report)
            for stage, who, t, report in (("solve", author, 1, "初稿"), ("audit", reviewer, 4, "原审"))])
        items = office.receipts(self.archive)
        items[self.ref]["bibliography"] = {"checked": [{"id": "1234567890123456"}]}
        self.state = dict(key=self.folder.name, jobs={}, selected=[], items=items)
        office.assign(self.state, self.ref, "director")
        for op, job in self.state["jobs"].items():
            expert = job["kind"] == "expert"
            system, packet = (office.briefing(job["prompt"]) if expert
                              else (office.SYSTEM, job["prompt"]))
            payload = review_integrity.CARBON.request(system, packet)
            payload["reasoning_effort"] = "high"
            proof = dict(request_sha256=digest(encode(payload)), grant=self.folder.name)
            answer = dict(verdict="退回", advice="范围见 1234567890123456" if expert else "依据不完整")
            job.update(state="done", verdict="退回", advice="范围见 【馆藏1】" if expert else "依据不完整")
            self.receipt(self.folder, op, proof, "gemini-4-carbon", answer)

    def receipt(self, folder, op, proof, model, answer):
        root = folder / "trial"
        (root / "objects").mkdir(parents=True, exist_ok=True)
        data = encode(dict(model=model, text=encode(answer).decode()))
        (root / "objects" / digest(data)).write_bytes(data)
        with closing(sqlite3.connect(root / "lab.db")) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS model_calls
                          (id TEXT PRIMARY KEY, inputs, result, settled, cost, bound, breach)""")
            db.execute("INSERT OR REPLACE INTO model_calls VALUES (?,?,?,6,1,2,0)",
                       (op, digest(encode(proof)), digest(data)))

    def control(self, supported=False, index=3):
        (self.lab / astra_check.POINTER).write_bytes(encode(self.astra.name))
        question = astra_check.CASES[index][1]
        packet = json.loads(astra_budget._body(astra_check.PROMPT, dict(control=question)))
        packet.update(max_output_tokens=4096, reasoning={"effort": "medium"})
        proof = dict(digest=digest(encode(packet)))
        self.receipt(self.astra, digest(encode([self.astra.name, index])), proof,
                     "gpt-6.3-astra", dict(supported=supported, advice="一般性判断"))

    def check(self, total=1, verified=1, original=1, astra_control=False):
        snapshot = deepcopy((self.state, self.archive))
        actual = review_integrity.audit(self.state, self.folder, self.archive)
        self.assertEqual(actual, dict(total=total, verified=verified, original=original,
                                      astra_control=astra_control))
        self.assertIs(type(actual["astra_control"]), bool)
        self.assertEqual((self.state, self.archive), snapshot)

    def test_historical_and_current_prompts_catalogue_numbers_and_late_review(self):
        self.control()
        self.state["items"][self.ref]["check"] = ""
        self.check(astra_control=True)
        self.check(astra_control=True)

    def test_old_clean_catalogue_id_requires_exact_advice_and_original_receipt(self):
        op = digest(encode(["expert", self.ref]))
        job = self.state["jobs"][op]
        job["prompt"]["bibliography"]["checked"][0]["id"] = "12abcdef34abcdef"
        job["advice"] = "范围见 12abcdef34abcdef"
        self.check(verified=0, original=0)
        system, data = office.briefing(job["prompt"])
        payload = review_integrity.CARBON.request(system, data)
        payload["reasoning_effort"] = "high"
        proof = dict(request_sha256=digest(encode(payload)), grant=self.folder.name)
        answer = dict(verdict="退回", advice=job["advice"])
        self.receipt(self.folder, op, proof, "gemini-4-carbon", answer)
        self.check()
        job["advice"] += "额外文字"
        self.check(verified=0, original=0)

    def test_old_raw_numeric_identifier_must_still_be_redacted(self):
        job = self.state["jobs"][digest(encode(["expert", self.ref]))]
        job["advice"] = "范围见 1234567890123456"
        self.check(verified=0, original=0)
        job["advice"] = "范围见 【馆藏1】"
        self.check()

    def test_missing_mismatched_or_ambiguous_vm_evidence(self):
        self.check()
        rows = self.archive["sessions"]
        for altered in (rows[:1], rows + [rows[1]], [rows[0], dict(rows[1], start=2)],
                        [dict(rows[0], report="不同初稿"), rows[1]],
                        [rows[0], dict(rows[1], report="不同原审")]):
            self.archive["sessions"] = altered
            self.check(original=0)

    def test_truncated_vm_draft_cannot_match_on_prefix(self):
        self.archive["sessions"][0]["report"] = "稿" * 4500 + "尾"
        originals = review_integrity._originals(self.archive)
        self.assertEqual(originals[self.ref]["draft"], "稿" * 4500 + "尾")

    def test_wrong_prompt_or_return_does_not_verify(self):
        job = next(iter(self.state["jobs"].values()))
        job["prompt"]["instruction"] += "变更"
        self.check(verified=0, original=0)
        job["verdict"] = "待证"
        self.check(0, 0, 0)

    def test_unrelated_or_duplicate_evidence_cannot_inflate_counts(self):
        job = next(iter(self.state["jobs"].values()))
        self.state["selected"].append(self.ref)
        self.state["jobs"]["other"] = dict(job, subject="unselected")
        self.check()
        self.state["jobs"]["duplicate"] = deepcopy(job)
        self.check(verified=0, original=0)

    def test_no_credit_for_altered_object_or_missing_database(self):
        for path in (self.folder / "trial/objects").iterdir():
            path.write_bytes(path.read_bytes() + b" ")
        self.check(verified=0, original=0)
        db = self.folder / "trial/lab.db"
        db.unlink()
        self.check(verified=0, original=0)
        self.assertFalse(db.exists())

    def test_only_exact_fourth_control_and_strict_false(self):
        self.control(index=2)
        self.check()
        for value in (True, 0, None, "false"):
            self.control(value)
            self.check()
        self.control()
        self.check(astra_control=True)

    def test_unsettled_or_invalid_receipts_never_count(self):
        self.control()
        for change in ("breach=1", "cost=NULL", "cost=3", "settled=NULL", "inputs='x'"):
            for folder in (self.folder, self.astra):
                with closing(sqlite3.connect(folder / "trial/lab.db")) as db, db:
                    db.execute("UPDATE model_calls SET breach=0, cost=1, settled=6")
                    db.execute("UPDATE model_calls SET " + change)
            self.check(verified=0, original=0)
