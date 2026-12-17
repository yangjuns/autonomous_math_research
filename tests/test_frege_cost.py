"""Keep the Frege VM quote, approval ceiling and accrued estimate separate."""
import tempfile
import unittest
from pathlib import Path

import institute_costs
import monitor
from lab.store import digest, encode


class FregeCost(unittest.TestCase):
    plan = dict(frege_baseline=True, agents=True, zone="us-central1-a",
                machine="n2-custom-8-32768", disk_gb=60, minutes=150,
                budget_usd=3, estimate_usd=1.20)
    job = dict(instance_id="10", started=100, expires=9100, cleanup="automatic")

    def test_finances_separates_estimate_cap_and_api_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab = Path(tmp)
            key = digest(encode(self.plan))
            folder = lab / "cloud-trial" / key
            folder.mkdir(parents=True)
            (folder / "plan.json").write_bytes(encode(self.plan))
            (folder / "job.json").write_bytes(encode(dict(
                self.job, key=key, decision="approved", automatic=True, authorized_usd=3)))
            costs = monitor.finances(lab, 123, 456, 1, now=4600)
        batch, = costs["batches"]
        self.assertEqual((batch["cap"], batch["estimate_usd"], batch["accrued"]),
                         (3_000_000_000, 1.20, 600_000_000))
        self.assertEqual((costs["spent"], costs["held"], costs["institute"]["total"]),
                         (123, 456, 600_000_123))

    def test_provider_times_and_missing_instance(self):
        estimate = institute_costs.vm_cost
        self.assertIsNone(estimate(self.plan, dict(self.job, instance_id=None), {}, 4600))
        self.assertEqual(estimate(self.plan, self.job, {}, 10000), 1_200_000_000)
        times = {"10": dict(started=120, deleted=3720)}
        self.assertEqual(estimate(self.plan, self.job, times, 10000), 480_000_000)

    def test_existing_compiler_and_standard_disk_keep_their_rates(self):
        plan = dict(self.plan, frege_baseline=False, analysis_mathlib=True, budget_usd=2)
        self.assertEqual(institute_costs.vm_cost(plan, self.job, {}, 3700), 480_000_000)
        ordinary = dict(plan, analysis_mathlib=False, disk_gb=10)
        self.assertEqual(institute_costs.vm_cost(ordinary, self.job, {}, 3700), 413_443_550)
