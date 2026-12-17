"""Offline shift allowance checks with isolated ledgers and a simulated clock."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import budget_policy
from lab import model_calls, shift
from lab.store import Store
from tools import strong_budget


class ShiftBudgetTest(unittest.TestCase):
    def setUp(self):
        self.lab = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", self.lab))
        self.clock = self.enterContext(patch.object(shift, "time")).time
        self.clock.return_value = 100
        self.path = self.lab / "shift-budget.json"
        self.envelope = dict(start=100, end=200, cap_nusd=30, claims={})
        self.path.write_text(json.dumps(self.envelope))
        self.batch = self.lab / "funding" / ("a" * 64)
        self.cloud = self.lab / "cloud-trial" / ("b" * 64)

    def test_new_receipts_use_standing_delegation_without_reading_appointments(self):
        plan = dict(state="pending", budget_usd=999.5, estimate_usd=900, cap=999_500_000_000)
        with patch.object(Path, "read_bytes", side_effect=AssertionError("unexpected disk lookup")):
            for cloud in (False, True):
                with self.subTest(cloud=cloud):
                    self.assertEqual(budget_policy.receipt(plan, cloud=cloud), dict(
                        approved_by="主 Agent", automatic=True, exclusive_limit_usd=1000,
                        authorized_usd=999.5))
                    with self.assertRaises(ValueError):
                        budget_policy.receipt(dict(plan, budget_usd=1000, cap=1000*10**9), cloud=cloud)

    def race(self, folders):
        start = Barrier(len(folders), timeout=10)

        def attempt(folder):
            start.wait()
            try:
                shift.claim(folder, 10)
            except shift.Limit:
                return None
            return str(folder.relative_to(self.lab))

        with ThreadPoolExecutor(max_workers=len(folders)) as pool:
            return [key for key in pool.map(attempt, folders) if key]

    def test_competing_controllers_cannot_exceed_shared_limit(self):
        folders = [self.lab / kind / f"{i:064x}" for i in range(6)
                   for kind in ("funding", "cloud-trial")]
        winners = self.race(folders)
        self.assertEqual(len(winners), 3)
        self.assertEqual(shift.active()["claims"], {key: 10 for key in winners})
        with self.assertRaises(shift.Limit):
            shift.claim(self.batch, 1)

    def full_window(self):
        self.clock.return_value = 1797415000
        claims = {str(self.batch.relative_to(self.lab)): 916_000_000_000}
        data = dict(start=1797414204, end=1797502256, cap_nusd=916_000_000_000,
                    extension="pro-review-20261216", claims=claims)
        for field, kind, key, usd in (("cloud_verification", "cloud-trial", "b", 60),
                                      ("verification_30cpu", "cloud-trial", "c", 40),
                                      ("growth_study", "funding", "d", 15)):
            invoice = kind + "/" + key * 64
            claims[invoice] = usd * 10**9
            data[field] = dict(invoice=invoice, cap_nusd=claims[invoice])
        return data

    def test_per_invoice_preserves_grants_and_duplicate_protection(self):
        data = self.full_window()
        self.path.write_text(json.dumps(data))
        new = self.lab / "funding" / ("e"*64)
        self.assertEqual(shift.total_limit(shift.active()), 1031*10**9)
        with self.assertRaises(shift.Limit):
            shift.claim(new, 1)
        grant = strong_budget._shift(self.batch.name, data["cap_nusd"])
        data["aggregate_policy"] = "per-invoice-20261216"
        self.path.write_text(json.dumps(data))
        self.assertIsNone(shift.total_limit(shift.active()))
        key = str(new.relative_to(self.lab))
        self.assertEqual(self.race([new]*6), [key])
        self.assertEqual(shift.active(), data | dict(claims=data["claims"] | {key: 10}))
        self.assertEqual(strong_budget._shift(self.batch.name, data["cap_nusd"]), grant)
        shift.check(new, 10)
        with self.assertRaises(shift.Limit):
            shift.claim(self.batch, 1)
        with self.assertRaises(shift.Limit):
            shift.check(self.batch, 1)
        trial = new / "trial"
        trial.mkdir(parents=True)
        (trial / "budget.json").write_text(json.dumps(dict(total_nusd=10)))
        shift.check_api(trial, 10)
        with self.assertRaises(shift.Limit):
            shift.check_api(trial, 11)
        with self.assertRaises(shift.Limit):
            shift.check_api(new.with_name("f"*64) / "trial", 1)
        for cloud in (False, True):
            plan = dict(state="pending", budget_usd=1000, estimate_usd=1, cap=1000*10**9)
            self.assertFalse(budget_policy.eligible(plan, cloud=cloud))
        self.clock.return_value = data["end"]
        self.assertIsNone(shift.active())

    def test_invalid_or_unrelated_per_invoice_policy_fails_closed(self):
        data = dict(self.full_window(), aggregate_policy="per-invoice-20261216")
        changes = [dict(aggregate_policy=None), dict(aggregate_policy="per-invoice"),
                   dict(start=data["start"]-1), dict(end=data["end"]+1),
                   dict(cap_nusd=data["cap_nusd"]+1), dict(extension="other"),
                   dict(claims={}), self.envelope]
        for field in ("cloud_verification", "verification_30cpu", "growth_study"):
            changes.extend(({field: None}, {field: dict(data[field], cap_nusd=1)}))
        for change in changes:
            with self.subTest(change=change):
                self.path.write_text(json.dumps(data | change))
                with self.assertRaises(shift.Limit):
                    shift.active()

    def test_per_invoice_report_keeps_individual_overrun_warning(self):
        from tools import night_report
        data = dict(self.full_window(), aggregate_policy="per-invoice-20261216")
        data["claims"]["funding/" + "e"*64] = 10**9
        lines = night_report.allocation(self.lab, self.clock.return_value, None, data)
        self.assertIn("不设合并上限", lines[0])
        self.assertIn("1,032.00 美元", lines[0])
        self.assertNotIn("已超额", "".join(lines))
        fin = dict(spent=0, held=0, institute={}, batches=[
            dict(kind="API", at=night_report.START, cap=amount, spent=amount, held=1)
            for amount in data["claims"].values()])
        text = "".join(night_report.money(fin, shift.total_limit(data)))
        self.assertNotIn("超出合并上限", text)
        self.assertIn("超出批准额度", text)

    def test_only_one_winner_per_invoice_even_with_spare_capacity(self):
        key = str(self.batch.relative_to(self.lab))
        self.assertEqual(self.race([self.batch] * 8), [key])
        with self.assertRaises(shift.Limit):
            shift.claim(self.batch, 1)
        shift.claim(self.cloud, 20)
        shift.check(self.cloud, 20)
        self.assertEqual(shift.active()["claims"][key], 10)

    def test_invalid_claims_leave_ledger_unchanged(self):
        for amount in (0, -1, True, 1.0, "10", 31):
            with self.subTest(amount=amount), self.assertRaises(shift.Limit):
                shift.claim(self.batch, amount)
        with self.assertRaises(shift.Limit):
            shift.claim(self.lab / "other" / self.batch.name, 10)
        self.assertEqual(shift.active(), self.envelope)

    def test_corrupt_ledger_blocks_claims_and_paid_calls(self):
        key = str(self.batch.relative_to(self.lab))
        for changes in (dict(cap_nusd=True), dict(end=100), dict(claims=[]),
                        dict(claims={key: 31}), dict(claims={key: -1}),
                        dict(claims={key: True}), dict(claims={"other": 1})):
            with self.subTest(changes=changes):
                self.path.write_text(json.dumps(self.envelope | changes))
                with self.assertRaises(shift.Limit):
                    shift.claim(self.cloud, 1)
                with self.assertRaises(shift.Limit):
                    shift.check_api(self.batch / "trial", 1)
        self.path.write_text("{")
        with self.assertRaises(shift.Limit):
            shift.active()

    def test_only_matching_trial_can_use_its_claim(self):
        shift.claim(self.batch, 10)
        shift.claim(self.cloud, 20)
        trial = self.batch / "trial"
        trial.mkdir(parents=True)
        budget = trial / "budget.json"
        budget.write_text(json.dumps(dict(total_nusd=10)))
        shift.check(self.batch, 10)
        shift.check_api(trial, 10)
        with self.assertRaises(shift.Limit):
            shift.check(self.batch, 9)
        for root in (self.lab, self.lab / "astra-100", self.cloud / "trial",
                     self.batch / "other", self.lab / "funding" / ("c" * 64) / "trial"):
            with self.subTest(root=root), self.assertRaises(shift.Limit):
                shift.check_api(root, 1)
        for bound in (0, -1, 11):
            with self.subTest(bound=bound), self.assertRaises(shift.Limit):
                shift.check_api(trial, bound)
        budget.write_text(json.dumps(dict(total_nusd=11)))
        with self.assertRaises(shift.Limit):
            shift.check_api(trial, 1)

    def test_reservations_require_claim_and_settlement_never_refills_shift(self):
        store = Store(self.batch / "trial")
        self.addCleanup(store.db.close)
        (store.root / "budget.json").write_text(json.dumps(
            dict(total_nusd=30, daily_nusd=30, per_job_nusd=30)))
        provider = SimpleNamespace(bound=30, timeout=10, model="offline")
        inputs = store.put(dict(test=True))
        with self.assertRaises(shift.Limit):
            model_calls.reserve(store, "op", inputs, provider)
        self.assertEqual(model_calls.balance(store)["reserved_nusd"], 0)
        shift.claim(self.batch, 30)
        model_calls.reserve(store, "op", inputs, provider)
        model_calls.settle(store, "op", {}, 1)
        with self.assertRaises(RuntimeError):
            model_calls.reserve(store, "op", inputs, provider)
        with self.assertRaises(model_calls.BudgetRefusal):
            model_calls.reserve(store, "next", inputs, provider)
        with self.assertRaises(shift.Limit):
            shift.claim(self.cloud, 1)

    def test_expired_or_missing_shift_cannot_authorize_office(self):
        self.clock.return_value = 99
        with self.assertRaises(shift.Limit):
            shift.claim(self.batch, 10)
        self.clock.return_value = 100
        shift.claim(self.batch, 10)
        strong_budget._shift(self.batch.name, 10)
        self.clock.return_value = 200
        self.assertIsNone(shift.active())
        with self.assertRaises(shift.Limit):
            strong_budget._shift(self.batch.name, 10)
        self.path.unlink()
        with self.assertRaises(shift.Limit):
            strong_budget._shift(self.batch.name, 10)
