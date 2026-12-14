import unittest

from lab.evaluation import freeze, grade


class Evaluation(unittest.TestCase):
    def test_controls(self):
        packet, key = freeze(
            [
                {"suite": s, "valid": v, "submission": "example", "reason": "line 2"}
                for s in ("written", "formal")
                for v in (True, False)
            ]
        )
        self.assertTrue(all("valid" not in p and "reason" not in p for p in packet))
        verdicts = {
            n: {"decision": "accept" if k["valid"] else "reject", "fault": k["reason"]}
            for n, k in key.items()
        }
        self.assertTrue(grade(key, verdicts)["passed"])
        for decision in ("accept", "reject", "abstain", "timeout", "missing"):
            bad = next(n for n in key if not key[n]["valid"])
            verdicts[bad] = {"decision": decision}
            result = grade(key, verdicts)
            self.assertFalse(result["passed"])
            self.assertEqual(
                result["written"]["flawed"]["error_rate"], float(decision == "accept")
            )
        self.assertFalse(grade({}, {})["passed"])
