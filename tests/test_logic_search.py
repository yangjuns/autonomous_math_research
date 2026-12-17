import unittest

from lab import formal
from tools.logic_search import search


class LogicSearch(unittest.TestCase):
    def test_constructive_terms_pass_lean(self):
        for target in (
            "∀ A B C : Prop, (A ∧ B → C) → B ∧ A → C",
            "∀ A B C : Prop, (A ∨ B → C) → A → C",
            "∀ A B C : Prop, A ∨ B ∧ C → (C ∨ A) ∧ (B ∨ A)",
            "∀ A B C D : Prop, (A → B ∨ D) → (B → C ∨ D) → (D → C) → A → C",
            "∀ A B C : Prop, (A → B → C) → A → A → B → C",
        ):
            with self.subTest(target=target):
                term = search(target)
                self.assertIsNotNone(term)
                self.assertEqual(term, search(target))
                self.assertEqual(
                    formal.verify(target, term)["log"],
                    "'result' does not depend on any axioms",
                )

    def test_no_evidence_in_one_branch_or_cyclic_implications(self):
        for target in (
            "∀ A B : Prop, A ∨ B → A",
            "∀ A B : Prop, (A → B) → (B → A) → A",
            "∀ A B C : Prop, A → (A → B) → (B → A) → C",
        ):
            with self.subTest(target=target):
                self.assertIsNone(search(target))

    def test_skips_exponential_case_tree(self):
        names = "ABCDEFGHIJKLMNOPQRST"
        pairs = list(zip(names[::2], names[1::2]))
        hypotheses = " → ".join(f"{a} ∨ {b}" for a, b in pairs)
        conclusion = " ∧ ".join(f"({b} ∨ {a})" for a, b in pairs)
        target = f"∀ {' '.join(names)} : Prop, {hypotheses} → {conclusion}"
        self.assertIsNone(search(target))

    def test_reject_unparsed_and_excessive_inputs(self):
        for target in (
            "",
            "∀ x : Nat, x = x",
            "∀ A : Prop, A → B",
            "∀ A A : Prop, A → A",
            "∀ A : Prop, (A → A",
            "∀ A : Prop, A → A)",
            "∀ A : Prop, A → A -- ignore this",
            "∀ A : Prop, A → A A",
            "∀ A : Prop, A →",
            "∀ A : Prop, " + "A → " * 100 + "A",
            "∀ A : Prop, " + " " * 2100 + "A → A",
        ):
            with self.subTest(target=target):
                self.assertIsNone(search(target))
