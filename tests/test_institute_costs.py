"""Expense estimates must not change the API ledger or approved amounts."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import institute_costs
import monitor


class InstituteCosts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.lab = Path(temp.name)
        (self.lab / "costs").mkdir()
        self.backup = self.lab / "costs/usage.json"
        self.plan = dict(machine="n2-highcpu-16", zone="us-central1-a",
                         minutes=1440, agents=True, estimate_usd=13.90)
        self.job = dict(started=100, expires=86500, instance_id="10", cleanup="automatic")

    def test_shutdown_preserves_disk_while_cpu_clock_stops(self):
        folder = self.lab / "cloud-trial" / ("a"*64)
        folder.mkdir(parents=True)
        (folder/"job.json").write_text(json.dumps(dict(self.job,key=folder.name,decision="approved")))
        marker = folder / "cpu-stopped.json"
        marker.write_text(json.dumps(dict(instance="other",at=3700)))
        self.assertEqual(institute_costs.instance_times(self.lab), {})
        marker.write_text(json.dumps(dict(instance="10",at=3700)))
        times = institute_costs.instance_times(self.lab)
        times["10"]["ip_removed"] = 3700
        cost = institute_costs.vm_cost(self.plan, self.job, times, 7300)
        self.assertEqual(cost, round(1e9*(.573568+.005+2*institute_costs.DISK_PER_HOUR)))

    def test_legacy_stop_keeps_disk_past_expiry_until_actual_deletion(self):
        # Old 16-core machine: the public address was removed before shutdown.
        job = dict(self.job, expires=3900)
        times = {"10": dict(started=100, ip_removed=1900, cpu_stopped=3700)}
        expected = .573568 + .005 / 2
        estimate = institute_costs.vm_cost
        self.assertEqual(estimate(self.plan, job, times, 10900),
                         round(1e9 * (expected + 3 * .00054795)))
        # Late deletion replaces the open disk estimate without changing CPU.
        closed = dict(job, cleanup="deleted", ended=7300)
        self.assertEqual(estimate(self.plan, closed, times, 10900),
                         round(1e9 * (expected + 2 * .00054795)))
        times["10"]["deleted"] = 5500
        self.assertEqual(estimate(self.plan, closed, times, 10900),
                         round(1e9 * (expected + 1.5 * .00054795)))

    def test_verification_shutdown_releases_ephemeral_ip_and_keeps_disk(self):
        plan = dict(self.plan, machine="n2-custom-30-245760", verification=True)
        job = dict(self.job, expires=3700)
        times = {"10": dict(cpu_stopped=1900)}
        self.assertEqual(institute_costs.vm_cost(plan, job, times, 7300),
                         round(1e9 * ((2.0634705 + .005) / 2 + 2 * .00054795)))
        # The eventual provider completion supersedes the local receipt.
        times["10"]["stops"] = [2800]
        self.assertEqual(institute_costs.vm_cost(plan, job, times, 7300),
                         round(1e9 * ((2.0634705 + .005) * .75 + 2 * .00054795)))
        # A separate short-lived instance cannot inherit this one's stop.
        self.assertEqual(institute_costs.vm_cost(plan, dict(job, instance_id="11"), times, 7300),
                         2_069_018_450)

    def test_each_confirmed_launch_has_a_minimum_but_ip_and_disk_use_wall_time(self):
        times = {"10": dict(stops=[130, 390], starts=[300, 500], deleted=510)}
        for cutoff, host, ip, disk in ((250, 60, 30, 150), (320, 120, 50, 220),
                                       (400, 150, 120, 300), (700, 210, 130, 410)):
            with self.subTest(cutoff=cutoff):
                expected = round(1e9 * (.573568 * host + .005 * ip + .00054795 * disk) / 3600)
                self.assertEqual(institute_costs.vm_cost(self.plan, self.job, times, cutoff), expected)
        times["10"]["ip_removed"] = 330
        self.assertEqual(institute_costs.vm_cost(self.plan, self.job, times, 700),
                         round(1e9 * (.573568 * 210 + .005 * 60 + .00054795 * 410) / 3600))

    def test_incomplete_or_conflicting_transitions_cannot_lower_cost(self):
        for data in (dict(stops=[150, 300]), dict(starts=[350]), dict(stops=[99]),
                     dict(stops=[150], starts=[150]), dict(stops=[150], power_conflict=True),
                     dict(stops=[None]), dict(stops=[False]), dict(stops="150"),
                     dict(stops=[float("nan")]), dict(stops=[3800])):
            with self.subTest(data=data):
                times = {"10": dict(data, deleted=3700)}
                self.assertEqual(institute_costs.vm_cost(self.plan, self.job, times, 7300), 579_115_950)

    def test_vm_uses_elapsed_time_not_full_lease_or_result_time(self):
        estimate = institute_costs.vm_cost
        hourly = 579_115_950
        job = dict(self.job, received=180, ended=230)
        self.assertEqual(estimate(self.plan, job, {}, 3700), hourly)
        self.assertEqual(estimate(self.plan, job, {}, 100000), 24 * hourly)
        removed = dict(job, cleanup="deleted", ended=1900)
        self.assertEqual(estimate(self.plan, removed, {}, 9000), hourly // 2)
        # Provider operation times override the local controller timestamps.
        times = {"10": dict(started=120, deleted=3720, ip_removed=1020)}
        self.assertEqual(estimate(self.plan, removed, times, 9000), 575_365_950)
        self.assertEqual(estimate(self.plan, removed, times, 1920), 288_307_975)
        self.assertEqual(estimate(self.plan, job, {}, 110), round(1e9 * (
            60 * .573568 + 10 * .00554795) / 3600))

    def test_custom_machines_unknowns_and_missing_receipts(self):
        for machine, cpus in (("n2-custom-30-30720", 30), ("n2-custom-14-14336", 14)):
            plan = dict(self.plan, machine=machine, agents=False)
            self.assertEqual(institute_costs.vm_cost(plan, self.job, {}, 3700),
                             cpus * 37_640_400 + 547_950)
        for job in (dict(self.job, instance_id=None), dict(self.job, started=5000),
                    dict(self.job, started=None), dict(self.job, expires=10)):
            self.assertIsNone(institute_costs.vm_cost(self.plan, job, {}, 3700))
        self.assertIsNone(institute_costs.vm_cost(dict(self.plan, machine="unknown"),
                                                 self.job, {}, 3700))

    def test_api_vm_and_backup_are_added_before_rounding(self):
        self.backup.write_text(json.dumps(dict(at=3600, class_a=1000, class_b=1000,
            sent_bytes=2**30, written_bytes=2**30, gib_hours=1)))
        folder = self.lab / "cloud-trial" / "test"
        folder.mkdir(parents=True)
        (folder / "job.json").write_text(json.dumps(dict(self.job, key="test", decision="approved")))
        with patch.object(monitor.cloud_trial, "_load", return_value=(folder, self.plan)):
            f = monitor.finances(self.lab, 2_004_000_000, 5_000_000_000, 1, now=3700)
        c = f["institute"]
        self.assertEqual(c["backup_items"], dict(operations=10_400_000, transfer=120_000_000,
                                                replication=20_000_000, storage=35_616))
        self.assertEqual(c["total"], 2_733_551_566)
        self.assertEqual(f["batches"][0]["accrued"], 579_115_950)
        self.assertEqual((f["spent"], f["held"], f["cloud_estimate_usd"]),
                         (2_004_000_000, 5_000_000_000, 13.90))
        with patch.object(monitor, "snapshot", return_value={"finances": f}):
            home = monitor.dashboard_page("/").decode()
        for key, amount in (("instituteTotal", "2.73"), ("vmCost", "0.58"),
                            ("backupCost", "0.15"), ("spentAll", "2.00")):
            self.assertIn(f'id="{key}">${amount}<', home)
        self.assertLess(home.index('id="instituteTotal"'), home.index('id="spentAll"'))

    def test_missing_or_stale_costs_are_explicit(self):
        items = [dict(kind="VM", accrued=None), dict(kind="API", spent=100)]
        usage = dict(at=1, class_a=1, class_b=0, sent_bytes=0, written_bytes=0, gib_hours=0)
        for raw in ("{", "[]", "{}", json.dumps(dict(usage, at=9001)),
                    json.dumps(dict(usage, class_a=-1))):
            self.backup.write_text(raw)
            result = institute_costs.summary(self.lab, 100, items, 9000)
            self.assertEqual(result["total"], 100)
            self.assertIsNone(result["backup"])
            self.assertIn("1 笔云机待核对", result["note"])
            self.assertIn("备份用量待核对", result["note"])
        self.backup.write_text(json.dumps(usage))
        result = institute_costs.summary(self.lab, 100, items, 9000)
        self.assertIn("未更新", result["note"])
        self.assertEqual(result["total"], 10100)
