"""Temporary evidence and a stubbed receipt reader. No production ledger access."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lab.providers import parse
from lab.store import digest, encode
from tests.test_chain_decisions import answer, chain
from tools import hypothesis_cycle as cycle, hypothesis_verdict as verdict, separation_agenda as agenda


class HypothesisVerdict(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.docs = root / "docs"
        self.dest = self.docs / "hypothesis-reviews"
        for folder in (self.dest, self.docs / "study-batches", self.docs / "study-registry"):
            folder.mkdir(parents=True)
        self.enterContext(patch.multiple(cycle, ROOT=self.docs, DECISIONS=self.dest))
        self.enterContext(patch.object(verdict.shift, "LAB", root))
        self.load = self.enterContext(patch.object(verdict.study_receipts, "load_study"))
        self.note = self.docs / "check.md"
        self.name = "pursuit-x10-y4-offline"
        self.window = self.docs / "study-batches" / (self.name + ".window")

    def prepare(self, *, length=4, end=None, final=True, failed=False):
        self.rows = chain(length, end)
        context = "整链复审。审查" if final else "逐项审查"
        if not final:
            for row in self.rows:
                row.update(audit=answer("已核"), audit_state="success")
        if failed:
            self.rows[(end or length) - 1].update(audit=None, audit_state="failed")
        other = [dict(index=length + i, question=f"other{i}", draft=None, audit=None,
                      draft_state="inflight" if i == 1 else "unsent", audit_state="unsent")
                 for i in range(1, 5)]
        self.steps = {key: [r["question"] for r in group] for key, group in (("lane", self.rows), ("other", other))}
        items = [dict(id=key, steps=steps, y=len(steps), title="标题", evidence="依据", next="再审",
                      stop="无凭据", targets=[]) for key, steps in self.steps.items()]
        mode = dict(review_mode="final") if final else {}
        raw = encode(dict(name=self.name, x=10, y=4, items=items, context=context, **mode))
        self.window.write_bytes(raw)
        gates = [dict(evidence=digest(raw)) for _ in self.rows + other]
        registry = encode(dict(candidate=dict(gates=gates)))
        self.manifest = self.docs / "study-registry" / ("000001-" + digest(registry) + ".json")
        self.manifest.write_bytes(registry)
        study = agenda.Study(self.name, "本地", context, tuple(r["question"] for r in self.rows + other),
                             "依据", 1, lanes=("lane",) * length + ("other",) * 4, manifest=digest(registry))
        self.enterContext(patch.object(agenda, "REGISTERED", (study,)))
        self.pointer = verdict.shift.LAB / study.pointer
        self.pointer.write_bytes(encode("f" * 64))
        self.load.return_value = dict(state="active", active=1, **mode), self.rows + other
        self.note.write_text("核验人 8ff85c31\n" + "\n".join(digest(encode(r)) for r in self.rows)
                             + ("\n无有效复审，改派。" if failed else ""))
        self.data = dict(window=self.name, lane="lane", owner="ada94dc2", reviewer="8ff85c31", review=self.note.name,
                         receipt_hash=digest(encode(self.rows)), audit_hash=digest(self.note.read_bytes()),
                         action="replace" if failed else "continue", finding="局部条件不足", next_step="检查界限")

    def records(self, **kwargs):
        return cycle.records(self.name, self.steps, {r["question"]: r for r in self.rows}, **kwargs)

    def refuse(self, **updates):
        with self.assertRaises(verdict.hs.ERRORS):
            verdict.register(**dict(self.data, **updates))
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_active_window_terminal_chain_and_idempotent_write(self):
        self.prepare(length=8, end=2)
        info = verdict.inspect(self.name, "lane", self.note.name)
        self.assertEqual(len(info["row_hashes"]), 8)
        self.assertNotIn("未披露", str(info))
        self.assertEqual(list(self.dest.iterdir()), [])
        result = verdict.register(**self.data)
        path = self.dest / result["file"]
        raw = path.read_bytes()
        self.assertEqual(path.name, self.name + "-" + digest(raw) + ".json")
        self.assertEqual(self.records(final=True), {"lane": parse(raw)})
        self.assertEqual(self.records(), {})
        self.assertEqual(verdict.register(**self.data), dict(result, state="unchanged"))
        with self.assertRaises(verdict.Refused):
            verdict.register(**dict(self.data, finding="已修改"))
        self.assertEqual(list(self.dest.iterdir()), [path])
        self.assertEqual(path.read_bytes(), raw)

    def test_failed_legacy_audit_allows_only_nonscholarly_replacement(self):
        self.prepare(final=False, failed=True)
        self.assertTrue(verdict.inspect(self.name, "lane")["replace_only"])
        for action in ("refuted", "continue", "formalize", "proved"):
            self.refuse(action=action)
        old = self.note.read_bytes()
        self.note.write_text("核验人 8ff85c31 " + self.data["receipt_hash"])
        self.refuse(audit_hash=digest(self.note.read_bytes()))
        self.note.write_bytes(old)
        verdict.register(**self.data)
        self.assertEqual(self.records(), {})
        self.assertEqual(self.records(include_failed=True)["lane"]["action"], "replace")

    def test_failed_first_review_needs_its_own_hash_and_can_only_replace(self):
        self.prepare(end=1, failed=True)
        info = verdict.inspect(self.name, "lane")
        self.assertTrue(info["replace_only"])
        self.assertEqual(info["failed_index"], 1)
        self.assertEqual(info["receipt_hash"], digest(encode(self.rows)))
        for action in ("refuted", "continue", "formalize", "proved"):
            self.refuse(action=action)
        body = "核验人 8ff85c31 无有效复审，改派 " + info["receipt_hash"] + " "
        # The last signed step is skipped. Its digest cannot stand in for the failed review.
        self.note.write_text(body + digest(encode(self.rows[-1])))
        self.refuse(audit_hash=digest(self.note.read_bytes()))
        self.note.write_text(body + digest(encode(self.rows[0])))
        self.data["audit_hash"] = digest(self.note.read_bytes())
        self.assertEqual(verdict.register(**self.data)["state"], "recorded")
        self.assertEqual(verdict.register(**self.data)["state"], "unchanged")
        self.assertEqual(self.records(final=True), {})
        self.assertEqual(self.records(final=True, include_failed=True)["lane"]["action"], "replace")

    def test_failed_deep_review_requires_original_prefix_and_skipped_suffix(self):
        self.prepare(length=8, end=3, failed=True)
        for i, change in ((0, dict(audit_state="unsent")), (1, dict(draft=answer("原命题已证：提前"))),
                          (2, dict(draft=answer("未决"))), (2, dict(audit=answer("伪造"))),
                          (2, dict(audit_state="inadmissible")), (2, dict(audit_state="held")),
                          (3, dict(draft_state="unsent")), (7, dict(audit=answer("多余")))):
            before = self.rows[i].copy()
            self.rows[i].update(change)
            with self.assertRaises(verdict.Refused):
                verdict.inspect(self.name, "lane")
            self.rows[i].update(before)
        self.assertEqual(verdict.inspect(self.name, "lane")["failed_index"], 3)
        verdict.register(**self.data)
        self.assertEqual(self.records(final=True), {})
        self.assertEqual(self.records(final=True, include_failed=True)["lane"]["action"], "replace")

    def test_legacy_failed_prefix_or_malformed_pair_never_counts(self):
        self.prepare(final=False)
        for change in (dict(draft_state="failed", draft=None), dict(audit=answer(" ")),
                       dict(audit_state="failed", audit=None), dict(draft=dict(claim="缺推导"))):
            self.rows[0] = dict(self.rows[1], index=1, question="q1", **change)
            self.load.return_value[1][0] = self.rows[0]
            with self.assertRaises(verdict.Refused):
                verdict.inspect(self.name, "lane")

    def test_legacy_cli_binds_all_pairs_and_audit_hash(self):
        self.prepare(final=False)
        self.note.write_text("核验人 8ff85c31 " + self.data["receipt_hash"])
        opts = ["--window", self.name, "--id", "lane", "--review", self.note.name]
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(verdict.main(opts + ["--inspect"]), 0)
        info = parse(output.getvalue())
        self.assertNotIn("未披露", str(info))
        opts += ["--owner", "ada94dc2", "--reviewer", "8ff85c31", "--audit-hash", info["audit_hash"],
                 "--receipt-hash", info["receipt_hash"], "--action", "refuted", "--finding", "限定", "--next", "另查"]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(verdict.main(opts), 0)
            self.assertEqual(self.records()["lane"]["action"], "refuted")
            self.note.write_text("复核已变更")
            self.assertEqual(verdict.main(opts), 1)
        self.assertEqual(len(list(self.dest.iterdir())), 1)

    def test_bad_identities_hashes_private_fields_and_symlinks(self):
        self.prepare()
        for change in (dict(owner="8ff85c31"), dict(owner="8FF85C31"), dict(reviewer="8ff85c3"),
                       dict(receipt_hash="0" * 64), dict(audit_hash="f" * 64), dict(action="proved"),
                       dict(lane="other"), dict(review="../check.md"), dict(review="docs/check.md"),
                       dict(finding="sk-" + "a" * 18), dict(next_step="/home/me/work"), dict(finding="未核 q1"),
                       dict(finding=" "), dict(next_step="a\nb")):
            with self.subTest(keys=list(change)):
                self.refuse(**change)
        alias = self.docs / "alias.md"
        alias.symlink_to(self.note)
        self.refuse(review=alias.name)
        self.note.write_text("核验人 8ff85c31 " + digest(encode(self.rows[-1])))
        self.refuse(audit_hash=digest(self.note.read_bytes()))

    def test_full_digest_does_not_override_missing_receipts_or_wrong_mode(self):
        self.prepare()
        report, _ = self.load.return_value
        report.pop("review_mode")
        self.refuse()
        report.update(review_mode="final")
        for state in ("failed", "rejected", "unsent", "held", "inadmissible", "inflight"):
            self.rows[-1].update(audit=None, audit_state=state)
            receipt_hash = digest(encode(self.rows))
            self.note.write_text("核验人 8ff85c31 无有效复审，改派 " + receipt_hash)
            self.refuse(receipt_hash=receipt_hash, audit_hash=digest(self.note.read_bytes()), action="replace")

    def test_reject_missing_approval_changed_window_order_and_evidence(self):
        self.prepare()
        for path in (self.window, self.manifest, self.pointer):
            original = path.read_bytes()
            path.write_bytes(original + b" " if path != self.pointer else encode("bad"))
            self.refuse()
            path.write_bytes(original)
        self.load.return_value[1].reverse()
        self.refuse()
        self.load.return_value = {"state": "unknown"}, []
        self.refuse()

    def test_exclusive_link_failure_cleans_temporary_and_never_overwrites_prior(self):
        self.prepare()
        with patch.object(verdict.os, "link", side_effect=FileExistsError):
            self.refuse()
        old = self.dest / (self.name + "-" + "f" * 64 + ".json")
        old.write_bytes(encode(dict(window=self.name, id="lane")))
        with self.assertRaises(verdict.Refused):
            verdict.register(**self.data)
        self.assertEqual(list(self.dest.iterdir()), [old])

    def test_two_concurrent_writers_share_one_immutable_record(self):
        self.prepare()
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(verdict.register, **self.data) for _ in range(2)]
            results = [call.result() for call in calls]
        self.assertCountEqual([item["state"] for item in results], ["recorded", "unchanged"])
        self.assertEqual(results[0]["file"], results[1]["file"])
        self.assertEqual(list(self.dest.iterdir()), [self.dest / results[0]["file"]])
