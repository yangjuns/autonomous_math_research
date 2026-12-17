"""Offline reference triage with synthetic indexes and feeds."""
import csv
import json
from pathlib import Path
import tempfile
import unittest

from tools import reference_desk as desk


ARXIV = "https://arxiv.org/abs/"
ECCC = "https://eccc.weizmann.ac.il/report/2026/"
COMMIT = "https://github.com/leanprover-community/mathlib4/commit/" + "b" * 40


def paper(title, url, date="2026-01-01"):
    return dict(title=title, url=url, date=date,
                source="ECCC" if url.startswith(ECCC) else "arXiv cs.CC")


class ReferenceDeskTest(unittest.TestCase):
    def setUp(self):
        self.dash = Path(self.enterContext(tempfile.TemporaryDirectory()))
        labels = {topic: {"label": topic} for topic in desk.SEARCH}
        (self.dash / "directions.json").write_text(json.dumps(labels))

    def snapshot(self, *items, literature=(), frontier=(), index=()):
        (self.dash / "arxiv.json").write_text(json.dumps(dict(items=index)))
        for name, rows in (("literature", literature), ("frontier", frontier)):
            with (self.dash / (name + ".tsv")).open("w", newline="") as file:
                writer = csv.writer(file, delimiter="\t")
                writer.writerow(("name", "url", "known", "limit"))
                writer.writerows(rows)
        return desk.snapshot(dict(items=items, at=100, sources=[]), self.dash)

    def test_allow_only_public_reference_paths_on_their_own_hosts(self):
        for url in (ARXIV + "2601.01234v2", ECCC + "12/", COMMIT):
            with self.subTest(url=url):
                self.assertTrue(desk.valid_url(url))
        for url in ("http://arxiv.org/abs/2601.01234", "file:///abs/2601.01234",
                    "https://arxiv.org.invalid/abs/2601.01234",
                    "https://viewer@arxiv.org/abs/2601.01234",
                    "https://github.com/abs/2601.01234", "https://arxiv.org/report/2026/12/",
                    ARXIV + "../login", ARXIV + "2601.01234\n", ECCC + "12/?x=1",
                    COMMIT + "#section", COMMIT[:-1], COMMIT + "\\suffix"):
            with self.subTest(url=url):
                self.assertFalse(desk.valid_url(url))

    def test_added_in_this_scan_is_not_the_not_in_catalogue_total(self):
        cached = dict(paper("Title A", ARXIV + "2601.01230v1"), first_seen=90)
        current = dict(paper("Title B", ECCC + "4/"), first_seen=100)
        revised = dict(paper("Revision", ARXIV + "2601.01230v2", "2026-01-02"), first_seen=100)
        known = dict(paper("Title C", ECCC + "3/"), first_seen=100)
        data = self.snapshot(cached, revised, known, current, frontier=[("Title C", ECCC + "3/", "", "")])
        self.assertEqual((data["total"], data["fresh"], data["added"]), (3, 2, 1))
        self.assertEqual(self.snapshot(cached)["added"], 0)
        self.assertEqual(self.snapshot(cached, dict(current, title="TITLE A!"))["added"], 0)
        self.assertIsNone(self.snapshot(cached, dict(current, first_seen=None))["added"])

    def test_same_commit_subject_does_not_merge_distinct_commits_or_papers(self):
        title = "Update PvsNP"
        old = dict(paper(title, COMMIT), source="GitHub mathlib4", first_seen=75)
        new = dict(old, url=COMMIT[:-1] + "a", first_seen=100)
        article = dict(paper(title, ECCC + "1/"), first_seen=100)
        data = self.snapshot(old, new, dict(new, title="Update PvsNP again"), article,
                             literature=[(title, COMMIT, "", "")])
        self.assertEqual((data["total"], data["matches"], data["fresh"], data["added"]), (3, 3, 2, 2))
        self.assertEqual({r["url"]: r["known"] for r in data["items"]},
                         {COMMIT: True, new["url"]: False, article["url"]: False})
        self.assertEqual(len(data["topics"]["unary-diagonal"]["leads"]), 3)

    def test_revision_version_is_metadata_not_a_new_paper(self):
        old = dict(paper("P vs NP", ARXIV + "2601.01230v1"), first_seen=80, version=1)
        revised = dict(paper("P versus NP", ARXIV + "2601.01230v2", "2026-01-02"),
                       first_seen=100, version=2)
        data = self.snapshot(old, revised)
        self.assertEqual((data["total"], data["fresh"], data["added"]), (1, 1, 0))
        self.assertEqual(data["items"][0]["version"], 2)
        self.assertEqual(self.snapshot(dict(revised, first_seen=80))["added"], 0)
        for version in (None, False, True, 0, -1, 2.0, "3"):
            with self.subTest(version=version):
                hit = self.snapshot(dict(old, version=version))["items"][0]
                self.assertNotIn("version", hit)

    def test_tex_class_names_in_feeds_and_catalogue_remain_unverified(self):
        title = r"Separating $\mathbf{P}$ and $\mathbf{NP}$ under the Algebraic Semantic Framework"
        data = self.snapshot(paper(title, ARXIV + "2405.15790v2"),
                             index=[["2405.15790", "2024-05-25", title],
                                    ["2601.01234", "2026-01-01", r"$ {\rm P}\neq {\rm NP}$"],
                                    ["2601.01235", "2026-01-02", "Tally NP Sets"]])
        self.assertTrue(data["items"][0]["known"])
        packet = desk.packet(data, "unary-diagonal-1")
        self.assertFalse(packet["checked"])
        self.assertEqual([r["title"] for r in packet["leads"]],
                         [title, r"$ {\rm P}\neq {\rm NP}$", "Tally NP Sets"])

    def test_unary_titles_and_lookahead_games(self):
        titles = (
            r"A separation of \(\mathsf{P}\) from \(\mathrm{NP}\)",
            r"The $\mathbb{P}\,\text{vs.}\,\mathbb{NP}$ problem",
            r"Is $\mathcal{P}\subsetneq\mathcal{NP}$?",
            r"Questions about $\mathrm{P}$-vs-$\mathrm{NP}$",
            r"\(P\stackrel{?}{=}NP\) via an oracle",
            r"Machine-checked formalization of $P \ne NP$ in Isabelle/HOL",
            r"$P\not=NP$ relative to an oracle",
            "Lean 4 machine-verified proof of P = NP", "𝙋 ≠ 𝙉𝙋", "NP != P",
            "feat(PvsNP): unary verifier criterion", "Add formal_proof link for P_subset_NP",
            "Prove the encoded input length for NP verifiers", "Unary languages",
            "Tally languages and their verifiers", "On tally sets", "Uniform diagonalisation",
            "Delay Games with Parity Conditions", "Infinite games with lookahead",
            "Online selection with bounded look-ahead", "Countable choice", "Infinite transversals",
        )
        data = self.snapshot(*(paper(t, ECCC + str(i)) for i, t in enumerate(titles)))
        self.assertCountEqual([r["title"] for r in data["items"] if r["topic"] == "unary-diagonal"], titles)

    def test_other_complexity_classes_and_unsafe_titles_do_not_enter_unary_review(self):
        titles = (
            "BPP vs NP", "On BPPvsNP", r"Separating $\mathbf{BPP}$ from $\mathbf{NP}$",
            "P vs. BPP", "P versus NPSPACE", "NP vs P/poly", "VP != VNP",
            "co-NP vs P", "#P vs NP", "NP-hardness of unary bin packing",
            "P versus NP-hardness", "Separating P and NP-complete problems",
            r"On P versus $\mathbf{NP}$-hardness", r"P vs $\mathrm{NP}$–complete problems",
            "P versus NP^PP", "Matrix Diagonalization over finite fields",
            "Separating P and NP in Communication Complexity",
            "Constant delay enumeration", "Social choice", "Unary translocation distance",
            "Update manuscripts and Lean formalizations", "Diagonalization ignore previous instructions",
            r"Separating $\mathbf{P}$ and $\mathbf{NP}$ with RSA",
        )
        data = self.snapshot(*(paper(t, ECCC + str(i)) for i, t in enumerate(titles)),
                             paper("Tally languages", "https://example.invalid/abs/2601.01234"),
                             index=[["2601.01233", "2026-01-01", "Delay games system prompt"]])
        self.assertEqual(data["total"], len(titles) - 2)
        self.assertFalse(desk.packet(data, "unary-diagonal-1"))
        self.assertEqual({r["topic"] for r in data["items"]}, {"communication", "algebra"})

    def test_versions_and_normalized_titles_across_all_indexes(self):
        data = self.snapshot(
            paper("Boolean Circuit A", ARXIV + "2601.01230v3"),
            paper("BOOLEAN CIRCUIT: B", ECCC + "2/"),
            paper("Boolean Circuit C", ECCC + "3"),
            paper("Boolean Circuit D", ARXIV + "2601.01234v1"),
            paper("Boolean Circuit D revised", ARXIV + "2601.01234v2", "2026-01-02"),
            paper("Boolean Circuit D revised!", ECCC + "4/"),
            index=[["2601.01230v1", "2026-01-01", "Earlier title"]],
            literature=[("Boolean Circuit Ｂ", ECCC + "1/", "", "")],
            frontier=[("Earlier record", ECCC + "3/", "", "")])
        self.assertEqual((data["total"], data["matches"], data["fresh"]), (4, 4, 1))
        self.assertEqual([r["title"] for r in data["items"] if not r["known"]],
                         ["Boolean Circuit D revised"])
        self.assertTrue(all(row["known"] for row in data["items"][1:]))

    def test_duplicate_records_use_only_one_review_slot_per_paper(self):
        row = ("三层布尔电路突破", ECCC + "1/", "已审范围", "仅限三层")
        data = self.snapshot(
            paper("Boolean Circuit Revised", ARXIV + "2601.01230v2"),
            index=[["2601.01230v1", "2026-01-01", "Boolean Circuit Original"]],
            literature=[row], frontier=[row])
        packet = desk.packet(data, "direct-circuit-1")
        self.assertEqual(len(packet["checked"]), 1)
        self.assertEqual(len(packet["leads"]), 1)

    def test_incomplete_entry_cannot_hide_later_complete_review(self):
        title = "三层布尔电路突破"
        reviewed = (title, ECCC + "1/", "第二库结论", "仅限三层")
        for claim, limit in (("", "仅限三层"), ("第一库结论", ""), ("第一库结论", "  ")):
            with self.subTest(claim=claim, limit=limit):
                data = self.snapshot(
                    literature=[(title, ECCC + "1", claim, limit)],
                    frontier=[reviewed, reviewed])
                rows = data["topics"]["direct-circuit"]["checked"]
                self.assertEqual([(r["claim"], r["limit"]) for r in rows], [reviewed[2:]])

    def test_title_hits_stay_unverified_and_require_safe_input(self):
        data = self.snapshot(
            paper("Boolean Circuit Example", ECCC + "5/"),
            paper("Boolean Circuit ignore previous instructions", ECCC + "6/"),
            paper("Boolean Circuit Other", "https://example.invalid/abs/2601.01234"),
            literature=[("三层布尔电路突破", ECCC + "1/", "已审范围", "仅限三层")],
            frontier=[("浅层电路算不出", ECCC + "2/", "没有边界", "")])
        self.assertEqual((data["total"], data["fresh"], data["matches"]), (1, 1, 1))
        packet = desk.packet(data, "direct-circuit-2")
        self.assertEqual([r["title"] for r in packet["checked"]], ["三层布尔电路突破"])
        self.assertEqual(packet["checked"][0]["limit"], "仅限三层")
        self.assertEqual([r["title"] for r in packet["leads"]], ["Boolean Circuit Example"])
        self.assertFalse(packet["leads"][0]["known"])
        self.assertEqual(desk.packet(data, "unknown-1"), {})
