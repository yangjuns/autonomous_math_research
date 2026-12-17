"""Only the new English question gate may admit unresolved objections."""

import unittest

from tests.test_english_topics import PROPOSAL, SEED
from tools import english_topics as topics

EVIDENCE = "Set both input bits to true. || The example uses equal bits despite a requirement for distinct bits."


class Screening(unittest.TestCase):
    def decide(
        self, claim, proof=EVIDENCE, limit="This applies to the stated example."
    ):
        answer = {"claim": claim, "proof": proof, "limit": limit}
        return topics.validate("screen", answer, proposal=PROPOSAL)

    def test_rejection_boundary(self):
        task = topics.prompt("screen", SEED, proposal=PROPOSAL)["task"]
        self.assertIn("90%", task)
        for percentage in [0, 50, 89, 90, 95, 100]:
            with self.subTest(percentage=percentage):
                verdict = self.decide(f"Return: {percentage}% - example")
                self.assertEqual(verdict["accepted"], percentage < 90)
                self.assertEqual(verdict["priority"], int(percentage < 90))

    def test_admit_at_low_priority_when_evidence_is_missing_or_uncertain(self):
        claim = "Return: 99% - example"
        low = {"accepted": True, "priority": 1}
        for weak in [
            "Return: The example looks wrong.",
            "Open: There may be a duplicate.",
            "Return: 101% - example",
            "Return: 100% - expensive",
        ]:
            self.assertEqual(self.decide(weak), low)
        for proof in [
            "The example does not work.",
            "Not in this proposal || The supplied example contradicts the definition.",
            EVIDENCE + " I am unsure.",
        ]:
            self.assertEqual(self.decide(claim, proof), low)
        self.assertEqual(self.decide("Pass: 9", "It is ambiguous."), low)
        self.assertEqual(self.decide("Pass: 9", "The scope is clear.")["priority"], 9)

    def test_strict_inputs_and_independent_final_review(self):
        for bad in ["Pass: 11", "invalid", "通过：8"]:
            with self.assertRaises(ValueError):
                self.decide(bad)
        for claim in ["Return: Not enough evidence.", "Open: A step is missing."]:
            answer = {"claim": claim, "proof": EVIDENCE, "limit": "Only this claim."}
            self.assertFalse(topics.validate("reviewer", answer)["accepted"])
