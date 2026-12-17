"""Read-only checks for the pinned graph importer. No Lean or network access."""
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from tools import graph_lean, theorem_library as library


class LeanGraphInput(unittest.TestCase):
    def test_missing_release_or_unreviewed_manifest(self):
        with patch.object(library, "CURRENT_ROOT", Path(__file__).resolve() / "missing"):
            with self.assertRaises(ValueError):
                graph_lean.load()
        with patch.object(library, "CURRENT_MANIFEST", "0" * 64):
            with self.assertRaises(ValueError):
                graph_lean.load()

    def test_statement_boundary_and_comments(self):
        source = """namespace Demo
theorem example (P : Prop) (h : P) :
    let Q := P
    Q := /- ghost /- nested -/ -/ h
theorem other : True := by trivial
end Demo
"""
        record = dict(path="demo/Main.lean", name="Demo.example", line=2)
        head, body = graph_lean._declaration(record, graph_lean._lines(source.encode()))
        self.assertEqual(head, "theorem example (P : Prop) (h : P) :\n    let Q := P\n    Q")
        self.assertEqual(list(body), [4])
        self.assertEqual(body[4].strip(), "h")
        with self.assertRaises(ValueError):
            graph_lean._declaration(record, graph_lean._lines(b"namespace Demo\ntheorem example : True"))


@unittest.skipUnless(library.CURRENT_ROOT.is_dir(), "offline Lean Complexity Notes v1.11.0 absent")
class PublishedLeanGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nodes, cls.edges = graph_lean.load()
        cls.index = {n["id"].removeprefix("lean:"): n for n in cls.nodes}

    def test_all_audited_canonical_declarations_have_exact_sources(self):
        verified = library.read(current=True)
        self.assertEqual(verified["state"], "ready")
        self.assertEqual(verified["version"], "v1.11.0")
        self.assertEqual((verified["works"], verified["theorems"], verified["audited_targets"],
                          verified["canonical_targets"]), (14, 195, 200, 188))
        self.assertEqual(sum(len(e["records"]) for e in verified["entries"]), 200)
        self.assertEqual(len(self.nodes), 188)
        self.assertEqual(len({n["label"] for n in self.nodes}), 188)
        self.assertEqual(len(self.index), 188)
        self.assertFalse(self.index.keys() & library.CURRENT_ALIASES.keys())
        _, files = library._release(current=True)
        checked = set()
        for entry in verified["entries"]:
            for row in entry["records"]:
                name = row["canonical"]
                self.assertIn(name, self.index)
                if row["role"] == "reused":
                    continue
                checked.add(name)
                node = self.index[name]
                self.assertEqual(set(node), {"id", "kind", "label", "statement", "scope", "source", "url", "group"})
                self.assertEqual(node["id"], "lean:" + name)
                self.assertEqual(node["kind"], "theorem")
                self.assertRegex(node["label"], r"^[一-鿿]{4,10}$")
                self.assertEqual(node["group"], entry["id"])
                self.assertIn(name, node["source"])
                self.assertEqual(node["scope"], entry["scope"])
                self.assertEqual(node["url"], "https://github.com/yangjuns/lean-complexity-notes/"
                                 f"blob/v1.11.0/{row['path']}#L{row['line']}")
                lines = files[row["path"]].decode().splitlines()
                original = "\n".join(lines[row["line"] - 1:])
                declaration = node["statement"].split("theorem ", 1)[1]
                self.assertTrue(original.startswith("theorem " + declaration + " :="), name)
                self.assertNotIn(":= by", declaration)
        self.assertEqual(checked, self.index.keys())

    def test_section_parameters_hypotheses_and_lets_survive(self):
        def head(name):
            return self.index[name]["statement"]

        self.assertIn("let S := Selected C row threshold Nat.log2", head("SparseWitness.logDiagonal"))
        self.assertTrue(head("SparseWitness.logDiagonal").endswith("¬ ∃ i, ∀ n, A i n ↔ S n"))
        self.assertEqual(head("DiagonalSelection.tailsExample").count("let "), 2)
        self.assertTrue(head("Preview.fixed").endswith("trace T n = T (trace T) n"))
        self.assertIn("(bound : ∀ x y, chi n x y = -1 → count cs x y ≤ D)", head("AffineError.weighted_error"))
        self.assertIn("variable {n w : Nat}", head("ProjectionDecode.short_tail_union"))
        self.assertIn("variable {I : Type} (s : Cycle I)", head("Matching.linear"))
        self.assertIn("variable {I : Type} {P : I → Row} {old : List Nat}", head("WidthFive.reduction"))
        self.assertNotIn("{q : I → Nat}", head("WidthFive.reduction"))
        self.assertNotIn("variable", head("ProjectionDecode.geometric"))
        self.assertNotIn("variable", head("Matching.partial_bound"))
        self.assertEqual(self.index["Preview.fixed"]["group"], "preview")
        self.assertEqual(self.index["DiagonalSelection.visits"]["group"], "diagonal")

    def test_explicit_references_and_aliases_only(self):
        pairs = {}
        for edge in self.edges:
            self.assertEqual(set(edge), {"source", "target", "kind", "reason"})
            self.assertEqual(edge["kind"], "uses")
            source, target = (edge[k].removeprefix("lean:") for k in ("source", "target"))
            self.assertIn(source, self.index)
            self.assertIn(target, self.index)
            self.assertNotEqual(source, target)
            self.assertRegex(edge["reason"], r"第 [1-9]\d* 行")
            self.assertIn(source, edge["reason"])
            self.assertNotIn((source, target), pairs)
            pairs[source, target] = edge["reason"]
        self.assertEqual(len(pairs), 192)
        self.assertIn("SparseWitness.visits", pairs["DiagonalSelection.visits", "SparseWitness.logSchedule"])
        self.assertIn(("Preview.fixed", "Masked.necessary"), pairs)
        self.assertIn(("Preview.builtPrefix", "Preview.fixed"), pairs)
        self.assertIn(("SubsetResidues.grouped", "DenseResidues.classification"), pairs)
        self.assertIn(("DenseResidues.spectrum", "DenseResidues.classification"), pairs)
        self.assertNotIn(("SubsetResidues.spectrum", "DenseResidues.classification"), pairs)
        # A local binder, an indirect helper use and two sibling bounds.
        self.assertNotIn(("Masked.reads", "Masked.necessary"), pairs)
        self.assertNotIn(("WidthFive.upper", "WidthFive.sharp"), pairs)
        self.assertNotIn(("Projection.sharp_lower", "Projection.sharp_upper"), pairs)

    def test_omission_namespace_scope_and_direct_citations(self):
        verified = library.read(current=True)
        entry = next(e for e in verified["entries"] if e["id"] == "omission")
        self.assertEqual({r["name"] for r in entry["records"] if r["role"] == "main"},
                         {"UnionOmission.sameLength", "PromiseOmission.lengthCriterion"})
        names = {name for name, row in self.index.items() if row["group"] == "omission"}
        self.assertEqual(names, set(entry["targets"]))
        self.assertEqual(len(names), 40)
        self.assertEqual({t.split(".")[0] for t in names},
                         {"LocalOmission", "UnionOmission", "PromiseOmission", "RootOmission"})
        def prefix(name):
            return self.index[name]["statement"].split("theorem ", 1)[0].strip()

        self.assertEqual(prefix("UnionOmission.sameLength"),
                         "variable {F I : Type} {D : Frame F} {ids : List I} {C : I → F → Prop} {n : Nat}")
        self.assertEqual(prefix("UnionOmission.defectAtLength"), "variable {F : Type}")
        self.assertEqual(prefix("PromiseOmission.lengthCriterion"), "variable {F : Type} (D : Frame F) (C N : F → Prop)")
        self.assertEqual(prefix("PromiseOmission.shortWitnesses"), "variable {F : Type} (D : Frame F)")
        self.assertEqual(prefix("RootOmission.along"),
                         "variable {F : Type} {K : F → F → F → Prop} {C : F → Prop} {root x : F}")
        for name in ("LocalOmission.uncovered", "UnionOmission.noCommonVertex",
                     "PromiseOmission.uniqueOmission", "RootOmission.fiveVertices"):
            self.assertEqual(prefix(name), "")
        pairs = {(e["source"][5:], e["target"][5:]): e["reason"] for e in self.edges
                 if e["target"][5:] in names or e["source"][5:] in names}
        self.assertEqual(len(pairs), 31)
        _, files = library._release(current=True)
        audit = files["omission/AUDIT.md"].decode()
        table = re.findall(r"^\| (\w+\.\w+) \| ([\w., ]+) \|$", audit, re.M)
        expected = [(src, dst) for dst, refs in table for src in refs.split(", ")]
        self.assertEqual(len(expected), len(pairs))
        self.assertEqual(set(expected), pairs.keys())
        self.assertTrue(all(src in names and dst in names for src, dst in pairs))
        self.assertIn(("RootOmission.along", "RootOmission.rootMissing"), pairs)
        self.assertNotIn(("DiagonalSelection.along", "RootOmission.rootMissing"), pairs)
        self.assertIn("第 244 行", pairs["LocalOmission.reflect", "UnionOmission.sameLength"])
        for target in ("UnionOmission.sameLength", "PromiseOmission.noDefect"):
            cross = {s for (s,t) in pairs if t == target and s.startswith("LocalOmission.")}
            self.assertEqual(cross, {"LocalOmission.descend", "LocalOmission.reflect"})

    def test_negative_cell_direct_citations(self):
        prefix = "lean:NegativeCells."
        nodes = {n["id"] for n in self.nodes if n["group"] == "negative"}
        self.assertEqual(len(nodes), 20)
        self.assertTrue(all(name.startswith(prefix) for name in nodes))
        expected = {
            "exchange": "constant split",
            "bound": "constant monotone split point",
            "cover": "monotone constant split exchange bound",
            "common": "cofinite",
            "blocks": "reduce",
            "adjacent": "common blocks cover clash",
            "finiteRows": "adjacent",
            "unbounded": "adjacent",
            "impossible": "finiteRows",
            "eventuallyPositive": "zeroPersists",
            "adjacentNotSufficient": "eventuallyPositive alternatingValues",
        }
        pairs = {(e["source"], e["target"]): e["reason"] for e in self.edges
                 if e["source"] in nodes or e["target"] in nodes}
        self.assertEqual(set(pairs), {(prefix + src, prefix + dst)
                                      for dst, refs in expected.items() for src in refs.split()})
        self.assertEqual(len(pairs), 23)
        # These proofs use the split tactic, not the theorem of the same name.
        for target in ("point", "alternatingValues", "adjacentNotSufficient"):
            self.assertNotIn((prefix + "split", prefix + target), pairs)
        self.assertIn("第 241 行", pairs[prefix + "zeroPersists", prefix + "eventuallyPositive"])
        example = prefix + "adjacentNotSufficient"
        self.assertIn("第 282 行", pairs[prefix + "eventuallyPositive", example])
        self.assertIn("第 284 行", pairs[prefix + "alternatingValues", example])
        self.assertIn("第 62 行", pairs[prefix + "split", prefix + "bound"])
        adjacent = self.index["NegativeCells.adjacent"]
        self.assertTrue(adjacent["url"].endswith("negative/Main.lean#L187"))
        self.assertTrue(adjacent["statement"].endswith("∃ N, ∀ t, N ≤ t → r ≤ k t + k (t+1)"))
        self.assertTrue(self.index["NegativeCells.unbounded"]["statement"].endswith(
            "∀ r, ∃ N, ∀ t, N ≤ t → r ≤ k t + k (t+1)"))

    def test_negative_two_row_hypotheses_and_alternating_budget(self):
        entries = library.read(current=True)["entries"]
        entry = next(e for e in entries if e["id"] == "negative")
        roles = {r["name"]: r["role"] for r in entry["records"]}
        for name, line, role in (("zeroPersists", 213, "support"), ("eventuallyPositive", 221, "main"),
                                 ("alternatingValues", 267, "support"), ("adjacentNotSufficient", 272, "main")):
            key = "NegativeCells." + name
            self.assertEqual(roles[key], role)
            self.assertTrue(self.index[key]["url"].endswith(f"negative/Main.lean#L{line}"))
        positive = self.index["NegativeCells.eventuallyPositive"]["statement"]
        self.assertIn("Hits S 2 ∧ Separated S ∧ Certificates S k", positive)
        self.assertTrue(positive.endswith("∃ N, ∀ t, N ≤ t → 0 < k t"))
        example = self.index["NegativeCells.adjacentNotSufficient"]["statement"]
        self.assertIn("∀ r, ∃ N, ∀ t, N ≤ t → r ≤ alternatingBudget t + alternatingBudget (t+1)", example)
        self.assertTrue(example.endswith("¬ ∃ S : Rule, Hits S 2 ∧ Separated S ∧ Certificates S alternatingBudget"))

    def test_hitting_matches_the_published_dependency_table(self):
        hitting = {n["id"] for n in self.nodes if n["group"] == "hitting"}
        self.assertEqual(len(hitting), 21)
        self.assertNotIn("UniformSpacing.visits", self.index)
        self.assertNotIn("UniformSpacing.along", self.index)
        budget = self.index["UniformSpacing.budgetCriterion"]
        self.assertTrue(budget["url"].endswith("hitting/Main.lean#L309"))
        self.assertEqual(budget["statement"], "theorem budgetCriterion {J : Type} (b c : J → Nat → Nat) :\n"
                                              "    Tall (Budget b c) ↔ Uniform (Budget b c)")
        _, files = library._release(current=True)
        audit = files["hitting/AUDIT.md"].decode()
        expected = set()
        for target, dependencies in re.findall(r"^\| (\w+) \| ([\w, ]+) \|$", audit, re.M):
            dst = "lean:UniformSpacing." + target
            if dst in hitting:
                for name in dependencies.split(", "):
                    src = "DiagonalSelection.visits" if name == "visits" else "UniformSpacing." + name
                    expected.add(("lean:" + src, dst))
        self.assertEqual(len(expected), 22)
        actual = {(e["source"], e["target"]) for e in self.edges if e["target"] in hitting}
        self.assertEqual(actual, expected)

    def test_any_changed_evidence_invalidates_the_whole_graph(self):
        read = library._file
        for filename in ("SHA256SUMS", "Main.lean", "AUDIT.md", "verify.py", "paper.pdf"):
            def changed(folder, name):
                raw = read(folder, name)
                return raw + b"\n" if name == filename else raw

            with self.subTest(filename=filename), patch.object(library, "_file", changed):
                with self.assertRaises(ValueError):
                    graph_lean.load()

    def test_reviewed_reference_must_occur_inside_the_proof(self):
        with patch.dict(graph_lean._TARGETS, {"Preview.fixed": ("不动点", {45: "builtPrefix"})}):
            with self.assertRaises(ValueError):
                graph_lean.load()

    def test_alias_must_match_audited_declaration_and_proof(self):
        with patch.dict(library.CURRENT_ALIASES, {"SparseWitness.visits": "Preview.coordinates"}):
            with self.assertRaisesRegex(ValueError, "mismatched Lean alias"):
                graph_lean.load()
