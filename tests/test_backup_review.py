import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import backup_review as review


NOW = 1_798_000_000.25
RUN = dict(ok=True, completed=1, pending=1, copy_first=True, reused_local=True,
           isolated_cache=True, remote_lists=1, list_local=1, list_remote=2, copy=3,
           restore_remote=4, verify_remote=5, total=16, local_recheck=0)


def line(age, row, cursor=None):
    item = dict(MESSAGE="sync_timing " + json.dumps(row),
                __REALTIME_TIMESTAMP=str(round((NOW - age) * 1e6)))
    if cursor:
        item["__CURSOR"] = cursor
    return json.dumps(item)


class BackupReviewTest(unittest.TestCase):
    def test_recent_coverage_counts_only_advances_and_never_discloses_ids(self):
        state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = state / "confirmed.json"
        self.assertEqual(review.coverage(state, NOW), dict(state="unavailable"))
        records = {}
        for k, captured, verified in (("a", 4010, 3700), ("b", 3550, 3500),
                                      ("c", 4000, 3460), ("d", 3390, 3250)):
            records[k*64] = dict(digest=k*64, id="1"*64, captured=NOW-captured, verified=NOW-verified)
        path.write_text(json.dumps(records))
        report = review.coverage(state, NOW)
        self.assertEqual(report, dict(state="ok", age_seconds=3390, intervals=2, unknown=0,
                                      at_least_5m=2, max_age_seconds=510))
        records["b"*64]["covered"] = NOW-3200
        path.write_text(json.dumps(records))
        report = review.coverage(state, NOW)
        self.assertEqual((report["state"], report["unknown"], report["intervals"]), ("partial", 2, 1))
        records["a"*64]["digest"] = "private"
        path.write_text(json.dumps(records))
        self.assertEqual(review.coverage(state, NOW), dict(state="unavailable"))

    def read(self, *lines, code=0, errors=b""):
        result = subprocess.CompletedProcess([], code, "\n".join(lines).encode(), errors)
        with patch.object(review.subprocess, "run", return_value=result) as run:
            report = review.summary(NOW)
        args = run.call_args.args[0]
        self.assertEqual(args[:4], ["journalctl", "--user", "-u", "math-research-sync.service"])
        for opt in ("--output=json", "--grep=^sync_timing ", f"--lines={review.LIMIT}"):
            self.assertIn(opt, args)
        self.assertEqual(run.call_args.kwargs["timeout"], 2)
        self.assertNotIn("private", json.dumps(report, allow_nan=False))
        return report

    def test_window_dedup_and_observed_remote_lists(self):
        absent = RUN.copy()
        del absent["remote_lists"]
        first = line(0, dict(RUN, extra="private"), "private")
        result = self.read(first, first, line(3599.9, dict(RUN, total=19)),
                           line(3600, RUN), line(-.1, RUN), line(30, absent),
                           line(31, dict(RUN, remote_lists=2)),
                           line(32, dict(RUN, copy_first=False, joined_capture=True, local_recheck=.4)),
                           line(33, dict(RUN, reused_local=False, local_recheck=.4)),
                           line(34, dict(RUN, isolated_cache=False)),
                           line(35, dict(RUN, pending=2, completed=2)),
                           json.dumps(dict(MESSAGE="private")))
        self.assertEqual((result["state"], result["completed"], result["generations"]), ("ok", 8, 9))
        self.assertEqual((result["normal"], result["single_list"], result["median_total"]), (4, 2, 17.5))
        self.assertEqual((result["local_recheck"], result["joined_capture"]), (2, 1))
        self.assertEqual(result["durations"], {
            "reused": dict(count=3, median_seconds=16, max_seconds=19),
            "joined": dict(count=1, median_seconds=16, max_seconds=16),
            "rechecked": dict(count=1, median_seconds=16, max_seconds=16),
        })

    def test_idle_partial_queue_failure_and_legacy_records(self):
        legacy = RUN.copy()
        del legacy["ok"], legacy["remote_lists"]
        result = self.read(line(1, dict(ok=True, completed=0, pending=0, total=1)),
                           line(2, dict(RUN, pending=2)), line(3, dict(ok=False, completed=0)),
                           line(4, dict(RUN, ok=False)), line(5, legacy),
                           line(6, dict(ok=True, completed=0, pending=1, total=1, wait_local=0)))
        self.assertEqual((result["completed"], result["idle"], result["deferred"]), (0, 1, 2))
        self.assertEqual((result["generations"], result["failed"], result["unknown"]), (1, 2, 1))
        self.assertEqual((result["state"], result["joined_capture"], result["single_list"]), ("partial", 0, 0))
        self.assertIsNone(result["median_total"])
        self.assertEqual(result["durations"], {})

    def test_cost_deltas_use_distinct_samples_and_preserve_their_time_range(self):
        with patch.object(review, "backup_cost") as cost:
            cost.return_value = (None, None, {})
            self.assertEqual(review.usage(None, NOW, None), {"state": "unavailable"})
            cost.return_value = (103, NOW - 1800, dict(operations=3, transfer=100))
            first = review.usage(None, NOW, None)
            self.assertIsNone(first["delta_nusd"])
            self.assertEqual(first, review.usage(None, NOW, first))
            cost.return_value = (110, NOW, dict(operations=4, transfer=106))
            second = review.usage(None, NOW, first)
            self.assertEqual(second["previous"], first["current"])
            self.assertEqual(second["delta_nusd"], dict(operations=1, transfer=6))
            for old in ({"current": first["current"]}, dict(first, rates_nusd=dict(class_b=800))):
                rebased = review.usage(None, NOW, old)
                self.assertIsNone(rebased["delta_nusd"])
                self.assertNotIn("previous", rebased)
                self.assertEqual(rebased["rates_nusd"]["class_b"], 400)
            self.assertEqual(second, review.usage(None, NOW+120, second))
            self.assertEqual(review.usage(None, NOW+3601, second)["state"], "stale")
            for at, n in ((NOW+1, 3), (NOW-1, 8), (NOW, 6)):
                cost.return_value = (n+110, at, dict(operations=n, transfer=110))
                bad = review.usage(None, NOW+120, second)
                self.assertEqual(bad["state"], "inconsistent")
                self.assertIsNone(bad["delta_nusd"])

    def test_malformed_or_inconsistent_rows_are_never_normal(self):
        bad = [dict(ok=1), dict(pending=True), dict(pending=0), dict(remote_lists=True),
               dict(copy=-1), dict(copy=0), dict(restore_remote=0), dict(verify_remote=0),
               dict(total=float("nan")), dict(total=1e308),
               dict(total=float("inf")), dict(total=1), dict(wait_local="private")]
        result = self.read("private", line(0, []), *(line(i + 1, dict(RUN, **d)) for i, d in enumerate(bad)))
        self.assertEqual(result["invalid"], len(bad) + 2)
        self.assertEqual(result["completed"], 0)
        self.assertIsNone(result["median_total"])

    def test_empty_limited_and_unavailable(self):
        self.assertEqual(self.read(code=1)["state"], "empty")
        self.assertEqual(self.read(code=1, errors=b"private")["state"], "unavailable")
        limited = self.read(*(line(i, RUN) for i in range(review.LIMIT + 1)))
        self.assertTrue(limited["limited"])
        self.assertEqual((limited["state"], limited["samples"]), ("partial", review.LIMIT))
        for exc in (FileNotFoundError("private"), subprocess.TimeoutExpired("private", 2)):
            with patch.object(review.subprocess, "run", side_effect=exc):
                result = review.summary(NOW)
            self.assertEqual(result, dict(at=NOW, window_seconds=3600, state="unavailable"))
