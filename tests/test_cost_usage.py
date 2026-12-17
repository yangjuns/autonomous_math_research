"""Offline fixtures only, including paginated Cloud Monitoring responses."""
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from lab.store import digest, encode
from tools import cost_usage as usage
import institute_costs


class BackupUsage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name)
        self.path = self.lab / "costs/usage.json"
        self.config = self.lab / "backup.json"
        self.config.write_text(json.dumps(dict(project="test-project", source=str(self.lab),
                                               remote="gs:math-research-test-project:/restic")))
        self.enterContext(patch.object(usage, "CONFIG", self.config))
        self.cli = self.enterContext(patch.object(usage, "_gcloud", side_effect=[
            "US\tSTANDARD\t2026-12-14T09:49:21+0000", "example"
        ]))
        self.network = self.enterContext(patch.object(usage, "urlopen"))

    def test_scoped_paginated_totals_and_atomic_private_file(self):
        cutoff = datetime(2026, 12, 16, tzinfo=timezone.utc)
        with patch.object(usage, "datetime", wraps=datetime) as clock:
            clock.now.return_value = cutoff

            def row(method, count, status="OK"):
                return dict(metric=dict(labels=dict(method=method, response_code=status)),
                            points=[dict(value=dict(int64Value=str(count)),
                                         interval=dict(endTime=(cutoff-timedelta(hours=1)).isoformat()))])

            def page(*rows, **kwargs):
                return BytesIO(json.dumps(dict(timeSeries=rows, **kwargs)).encode())

            self.network.side_effect = [
                page(row("ListObjects", 2), row("ReadObject", 8), nextPageToken="next"),
                page(row("DeleteObject", 3), row("ReadObject", 7, "CANCELLED"), row("WriteObject", 1)),
                page(row("ReadObject", 200), row("ListObjects", 10), row("ReadObject", 4, "UNAVAILABLE")),
                page(row("WriteObject", 2**30), row("SetIamPolicy", 500)),
            ]
            usage.refresh(self.lab)
        self.assertEqual(json.loads(self.path.read_bytes()), dict(
            methods=dict(lists=2, reads=8, list_bytes=10, read_bytes=200),
            at=cutoff.timestamp(), class_a=3, class_b=8, sent_bytes=210, written_bytes=2**30, gib_hours=1.5))
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        for i, call in enumerate(self.network.call_args_list):
            request = call.args[0]
            url = urlsplit(request.full_url)
            self.assertEqual(url.netloc, "monitoring.googleapis.com")
            self.assertEqual(request.get_method(), "GET")
            params = parse_qs(url.query)
            self.assertIn('resource.labels.bucket_name="math-research-test-project"', params["filter"][0])
            self.assertEqual(params.get("pageToken"), ["next"] if i == 1 else None)
            self.assertEqual(params["aggregation.perSeriesAligner"], ["ALIGN_SUM"])

    def test_reject_unpriced_hierarchical_or_unknown_namespace_before_metrics(self):
        for mode in ("True", "unrecognized"):
            self.cli.side_effect = [f"US\tSTANDARD\t2026-12-14T09:49:21+0000\t{mode}"]
            with self.assertRaisesRegex(ValueError, "unsupported bucket pricing"):
                usage.refresh(self.lab)
            self.network.assert_not_called()
            self.assertFalse(self.path.exists())

    def test_seed_required_and_configuration_checked_before_network(self):
        with patch.object(usage.threading, "Thread") as thread:
            usage.start(self.lab)
            thread.assert_not_called()
        usage.refresh(self.lab, automatic=True)
        original = json.loads(self.config.read_bytes())
        for key, value in (("source", "/"), ("remote", "gs:elsewhere:/restic"), ("project", "invalid?")):
            self.config.write_text(json.dumps(dict(original, **{key: value})))
            with self.assertRaises(ValueError):
                usage.refresh(self.lab)
        self.cli.assert_not_called()
        self.network.assert_not_called()

    def _trial(self, name, instance, *, project="test-project", zone="us-central1-a",
               decision="approved", key=None):
        plan = encode(dict(project=project, zone=zone, name=name))
        folder = self.lab / "cloud-trial" / digest(plan)
        folder.mkdir(parents=True)
        (folder / "plan.json").write_bytes(plan)
        (folder / "job.json").write_bytes(encode(dict(decision=decision, key=key or folder.name,
                                                     instance_id=instance)))
        return folder

    @staticmethod
    def _operation(name, instance, op="delete", seconds=600, **changes):
        link = "https://www.googleapis.com/compute/v1/projects/test-project/zones/us-central1-a/instances/"
        row = dict(targetId=instance, targetLink=link + name, operationType=op, status="DONE",
                   endTime=datetime.fromtimestamp(seconds, timezone.utc).isoformat())
        return dict(row, **changes)

    def test_operation_times_only_for_recorded_instances(self):
        self.path.parent.mkdir()
        name = "math-verify-1234567890abcdef"
        self._trial(name, "9")
        time_file = self.path.with_name("instances.json")
        time_file.write_text(json.dumps({"9": {"started": 100}}))
        delete = self._operation(name, "9")
        self.cli.side_effect = [json.dumps([delete, dict(delete, targetId="1"),
            self._operation(name + "1", "9", seconds=800),
            self._operation(name, "9", seconds=800, status="RUNNING"),
            self._operation(name, "9", seconds=800, targetLink=delete["targetLink"].replace(
                "/test-project/", "/other-project/")),
            self._operation(name, "9", seconds=800, targetLink=delete["targetLink"].replace(
                "/us-central1-a/", "/us-central1-b/")),
            dict(delete, operationType="deleteAccessConfig", error={"errors": ["failed"]})])]
        usage._instances(self.lab, "test-project")
        usage._instances(self.lab, "test-project")
        self.assertEqual(json.loads(time_file.read_bytes()), {"9": {"started": 100, "deleted": 600}})
        self.cli.assert_called_once()

    def test_power_history_merges_only_completed_operations_for_the_approved_vm(self):
        self.path.parent.mkdir()
        name = "math-verify-acbd"
        self._trial(name, "9")
        def op(action, at):
            return self._operation(name, "9", action, at)

        stop = op("stop", 130)
        ignore = op("stop", 320)
        self.cli.side_effect = [
            json.dumps([stop, op("insert", 100), stop, dict(ignore, targetId="8"),
                        dict(ignore, status="RUNNING"), dict(ignore, error={"errors": ["failed"]}),
                        dict(ignore, targetLink=ignore["targetLink"].replace("acbd", "abcd")),
                        dict(ignore, targetLink=ignore["targetLink"].replace("test-project", "another"))]),
            # The second stop and deletion arrive before the missing start.
            json.dumps([op("delete", 600), op("stop", 390), stop]),
            json.dumps([op("start", 300), op("stop", 390), op("start", 300)]),
        ]
        plan = dict(agents=True, zone="us-central1-a", machine="n2-highcpu-16", minutes=10)
        job = dict(instance_id="9", started=90)
        usage._instances(self.lab, "test-project")
        times = institute_costs.instance_times(self.lab)
        self.assertEqual(times, {"9": dict(started=100, stops=[130])})
        usage._instances(self.lab, "test-project")
        times = institute_costs.instance_times(self.lab)
        self.assertEqual(institute_costs.vm_cost(plan, job, times, 800),
                         round(1e9 * (.573568 + .005 + .00054795) * 500 / 3600))
        usage._instances(self.lab, "test-project")
        usage._instances(self.lab, "test-project")
        self.assertEqual(self.cli.call_count, 3)
        times = institute_costs.instance_times(self.lab)
        self.assertEqual(times, {"9": dict(started=100, stops=[130, 390], starts=[300], deleted=600)})
        self.assertEqual(institute_costs.vm_cost(plan, job, times, 800),
                         round(1e9 * (.573568 * 150 + .005 * 120 + .00054795 * 500) / 3600))

    def test_shutdown_marker_allows_late_provider_stop_even_after_cached_delete(self):
        self.path.parent.mkdir()
        name = "math-office-fdc"
        folder = self._trial(name, "8")
        job = json.loads((folder / "job.json").read_bytes())
        (folder / "job.json").write_bytes(encode(dict(job, started=90)))
        (folder / "cpu-stopped.json").write_bytes(encode(dict(instance="8", at=305)))
        self.path.with_name("instances.json").write_bytes(encode({"8": dict(started=100, deleted=600)}))
        self.cli.side_effect = [json.dumps([self._operation(name, "8", "stop", 300)])]
        usage._instances(self.lab, "test-project")
        usage._instances(self.lab, "test-project")
        self.cli.assert_called_once()
        times = institute_costs.instance_times(self.lab)
        self.assertEqual(times["8"]["stops"], [300])
        self.assertEqual(times["8"]["cpu_stopped"], 305)

    def test_malformed_start_cannot_freeze_cost_at_an_earlier_stop(self):
        self.path.parent.mkdir()
        name = "math-verify-ab12"
        self._trial(name, "7")
        self.path.with_name("instances.json").write_bytes(encode({"7": dict(started=100, stops=[300])}))
        self.cli.side_effect = [json.dumps([self._operation(name, "7", "start", endTime=None)]),
                                json.dumps([self._operation(name, "7", "stop", 300)]),
                                json.dumps([self._operation(name, "7", "start", 500)])]
        with self.assertLogs(level="WARNING"):
            usage._instances(self.lab, "test-project")
        usage._instances(self.lab, "test-project")
        self.assertTrue(institute_costs.instance_times(self.lab)["7"]["power_conflict"])
        usage._instances(self.lab, "test-project")
        self.assertEqual(institute_costs.instance_times(self.lab)["7"],
                         dict(started=100, stops=[300], starts=[500]))

    def test_uncreated_vm_requires_both_provider_and_controller_evidence(self):
        self.path.parent.mkdir()
        name = "math-verify-ab12"
        folder = self._trial(name, None)
        plan = json.loads((folder / "plan.json").read_bytes())
        plan["machine"] = "n2-custom-64-131072"
        new = folder.with_name(digest(encode(plan)))
        folder.rename(new)
        (new / "plan.json").write_bytes(encode(plan))
        job = dict(key=new.name, decision="approved", state="failed", started=100, ended=500,
                   failure="CPUS_ALL_REGIONS", cleanup="not_created")
        (new / "job.json").write_bytes(encode(job))
        error = dict(errors=[dict(code="QUOTA_EXCEEDED", message="Quota 'CPUS_ALL_REGIONS' exceeded")])
        op = self._operation(name, "97", "insert", 400, error=error,
                             insertTime=datetime.fromtimestamp(101, timezone.utc).isoformat())
        self.assertIsNone(institute_costs.vm_cost(plan, job, {}, 600))
        for rows in ([], [dict(op, error=None)], [dict(op, status="RUNNING")],
                     [dict(op, operationType="delete")], [op, dict(op, error=None)],
                     [dict(op, insertTime="1970-01-01T00:02:00")], [dict(op, targetId="")],
                     [dict(op, endTime="1970-01-01T00:08:30+00:00")],
                     [dict(op, targetLink=op["targetLink"]+"x")],
                     [dict(op, error=dict(errors=[dict(code="QUOTA_EXCEEDED", message="DISKS")]))]):
            self.cli.side_effect = [json.dumps(rows)]
            usage._instances(self.lab, "test-project")
            self.assertEqual(institute_costs.instance_times(self.lab), {})
        self.cli.reset_mock()
        self.cli.side_effect = [json.dumps([op])]
        usage._instances(self.lab, "test-project")
        usage._instances(self.lab, "test-project")
        self.cli.assert_called_once()
        times = institute_costs.instance_times(self.lab)
        self.assertEqual(institute_costs.vm_cost(plan, job, times, 600), 0)
        self.assertIsNone(institute_costs.vm_cost(plan, job, times, 450))
        self.assertIsNone(institute_costs.vm_cost(plan, job, times | {"97": dict(started=101)}, 600))
        for bad in (dict(instance_id=None), dict(started=102), dict(key="a"*64),
                    dict(ended=350), dict(decision="denied"), dict(state="running"),
                    dict(cleanup="unknown"), dict(failure="timeout")):
            self.assertIsNone(institute_costs.vm_cost(plan, dict(job, **bad), times, 600))

    def test_operation_filter_covers_approved_families_and_skips_complete_histories(self):
        self.path.parent.mkdir()
        names = ["math-office-" + "a" * 16, "math-trial-" + "b" * 24, "math-verify-" + "c" * 16,
                 "analysis-lean-" + "d" * 16, "analysis-queue-0123456789-0", "analysis-queue-0123456789-1",
                 "math-trial-frege-" + "e" * 16, "math-trial-frege-" + "f" * 16]
        rows = []
        for i, name in enumerate(names, 1):
            self._trial(name, str(i))
            rows.append(self._operation(name, i, "insert", 100))
            if i < len(names):
                rows.append(self._operation(name, i))
        rows.append(self._operation(names[0], 1, "deleteAccessConfig", 120))
        self.cli.side_effect = [json.dumps(rows), json.dumps([
            self._operation(names[0], 1, seconds=999), self._operation(names[-1], len(names))])]
        usage._instances(self.lab, "test-project")
        usage._instances(self.lab, "test-project")
        usage._instances(self.lab, "test-project")
        self.assertEqual(self.cli.call_count, 2)
        for call, expected in zip(self.cli.call_args_list, [names, names[-1:]]):
            self.assertIn("--project=test-project", call.args)
            arg = next(a for a in call.args if a.startswith("--filter="))
            pattern = arg.removeprefix("--filter=targetLink~'").removesuffix("'")
            self.assertEqual([n for n in names if re.search(pattern, self._operation(n, 1)["targetLink"])],
                             expected)
        expected = {str(i): {"started": 100, "deleted": 600} for i in range(1, len(names) + 1)}
        expected["1"]["ip_removed"] = 120
        self.assertEqual(json.loads(self.path.with_name("instances.json").read_bytes()), expected)

    def test_no_lookup_for_wrong_scope_or_unbound_plan(self):
        self._trial("math-verify-a", "1", project="other-project")
        self._trial("math-trial-b", "2", zone="us-central1-b")
        self._trial("math-office-c", "3", key="wrong-folder")
        self._trial("analysis-lean-d", "4", decision="denied")
        self._trial("analysis-queue-1234567890-0", None)
        self._trial("analysis-queue-1234567890-1", "bad-id")
        self._trial("other-machine", "7")
        self._trial("math-trial-.*", "8")
        bad = self._trial("math-trial-frege-f", "9")
        (bad / "plan.json").write_bytes((bad / "plan.json").read_bytes().replace(b"frege-f", b"frege-a"))
        with self.assertLogs(level="WARNING"):
            usage._instances(self.lab, "test-project")
        self.cli.assert_not_called()
        self.assertFalse(self.path.with_name("instances.json").exists())

    def test_conflicting_names_for_one_id_preserve_prior_records(self):
        self.path.parent.mkdir()
        path = self.path.with_name("instances.json")
        path.write_text(json.dumps({"7": {"started": 100}}))
        self._trial("math-trial-frege-1234567890abcdef", "7")
        self._trial("math-verify-1234567890abcdef", "7")
        with self.assertRaisesRegex(ValueError, "conflicting VM"):
            usage._instances(self.lab, "test-project")
        self.cli.assert_not_called()
        self.assertEqual(json.loads(path.read_bytes()), {"7": {"started": 100}})

    def test_partial_history_can_finish_without_rewriting_unchanged_results(self):
        self.path.parent.mkdir()
        name = "analysis-lean-1234567890abcdef"
        self._trial(name, "7")
        path = self.path.with_name("instances.json")
        path.write_text(json.dumps({"7": {"deleted": 600}}))
        self.cli.side_effect = [json.dumps([self._operation(name, "7")]),
                                json.dumps([self._operation(name, "7", "insert", 100)])]
        with patch.object(usage, "_save") as save:
            usage._instances(self.lab, "test-project")
            save.assert_not_called()
        usage._instances(self.lab, "test-project")
        self.assertEqual(json.loads(path.read_bytes()), {"7": {"started": 100, "deleted": 600}})

    def test_inconsistent_operation_times_never_complete_the_cached_history(self):
        self.path.parent.mkdir()
        path = self.path.with_name("instances.json")
        name = "math-verify-1234567890abcdef"
        self._trial(name, "7")
        prior = {"7": {"started": 100}}
        path.write_bytes(encode(prior))
        delete = self._operation(name, "7")
        conflict = self._operation(name, "7", seconds=700)
        for rows in (
            [dict(delete, endTime="1970-01-01T00:10:00")],
            [dict(delete, endTime=None)],
            [dict(delete, endTime="unknown")],
            [self._operation(name, "7", seconds=99)],
            [delete, conflict], [conflict, delete],
            [delete, self._operation(name, "7", "insert", 101)],
            [delete, self._operation(name, "7", "deleteAccessConfig", 99)],
            [delete, self._operation(name, "7", "deleteAccessConfig", 601)],
        ):
            with self.subTest(rows=rows), self.assertLogs(level="WARNING"):
                self.cli.side_effect = [json.dumps(rows)]
                usage._instances(self.lab, "test-project")
                self.assertEqual(json.loads(path.read_bytes()), prior)
        self.cli.side_effect = [json.dumps([delete, dict(delete, endTime="1970-01-01T01:10:00+01:00")])]
        usage._instances(self.lab, "test-project")
        self.assertEqual(json.loads(path.read_bytes()), {"7": {"started": 100, "deleted": 600}})

    def test_invalid_cached_pair_needs_a_complete_replacement_without_blocking_other_vms(self):
        self.path.parent.mkdir()
        path = self.path.with_name("instances.json")
        first, second = "math-trial-frege-1234567890abcdef", "analysis-lean-1234567890abcdef"
        self._trial(first, "7")
        self._trial(second, "8")
        path.write_bytes(encode({"7": {"started": 700, "deleted": 600}}))
        self.cli.side_effect = [
            json.dumps([self._operation(first, "7", "insert", 100),
                        self._operation(second, "8"), self._operation(second, "8", "insert", 100)]),
            json.dumps([self._operation(first, "7"), self._operation(first, "7", "insert", 100),
                        self._operation(second, "8", "deleteAccessConfig", 500)])]
        with self.assertLogs(level="WARNING"):
            usage._instances(self.lab, "test-project")
        self.assertEqual(json.loads(path.read_bytes()), {"7": {"started": 700, "deleted": 600},
                                                         "8": {"started": 100, "deleted": 600}})
        usage._instances(self.lab, "test-project")
        usage._instances(self.lab, "test-project")
        self.assertEqual(self.cli.call_count, 2)
        # A late IP event for the already complete second VM cannot change its estimate.
        self.assertNotIn(second, " ".join(self.cli.call_args.args))
        self.assertEqual(json.loads(path.read_bytes()), {"7": {"started": 100, "deleted": 600},
                                                         "8": {"started": 100, "deleted": 600}})

    def test_no_zero_cache_from_empty_first_response(self):
        self.network.return_value = BytesIO(b'{"timeSeries":[]}')
        with self.assertRaisesRegex(ValueError, "empty usage"):
            usage.refresh(self.lab)
        self.assertFalse(self.path.exists())

    def test_method_changes_require_adjacent_monotone_compatible_samples(self):
        old = dict(at=100, class_a=55, class_b=30, sent_bytes=820, written_bytes=150, gib_hours=1)
        first = dict(old, at=200, methods=dict(lists=15, reads=20, list_bytes=10, read_bytes=800))
        second = dict(first, at=300, class_a=60, class_b=35, sent_bytes=850,
                      methods=dict(lists=17, reads=23, list_bytes=16, read_bytes=819))
        with patch.object(usage, "_collect", side_effect=[old, first, second]) as collect:
            for _ in range(2):
                self.assertNotIn("method_changes", usage.refresh(self.lab))
            item = usage.refresh(self.lab)
            self.assertEqual(item["method_changes"], dict(start=200, end=300, lists=2, reads=3,
                                                            list_bytes=6, read_bytes=19))
            with patch.object(usage.time, "time", return_value=305):
                self.assertEqual(usage.refresh(self.lab, automatic=True), item)
            self.assertEqual(collect.call_count, 3)
        for change in (dict(lists=21), dict(reads=26), dict(list_bytes=25), dict(read_bytes=799),
                       dict(reads=True), dict(list_bytes=None)):
            bad = dict(second, methods=dict(second["methods"], **change))
            self.assertIsNone(usage._method_changes(first, bad))
        self.assertIsNone(usage._method_changes(first, first))

    def test_failed_or_truncated_refresh_preserves_last_good_totals(self):
        original = dict(at=5000, class_a=55, class_b=30, sent_bytes=800, written_bytes=150, gib_hours=1)
        with patch.object(usage, "_collect", return_value=original) as collect:
            usage.refresh(self.lab)
            with patch.object(usage.time, "time", return_value=5001):
                usage.refresh(self.lab, automatic=True)
            collect.assert_called_once()
            for key in ("class_a", "class_b", "sent_bytes", "written_bytes"):
                collect.return_value = dict(original, at=6000, **{key: 0})
                with self.assertRaises(ValueError):
                    usage.refresh(self.lab)
            collect.side_effect = TimeoutError
            with self.assertRaises(TimeoutError):
                usage.refresh(self.lab)
        self.assertEqual(json.loads(self.path.read_bytes()), original)
