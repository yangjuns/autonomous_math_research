"""Operational statistics from a temporary synthetic dispatch ledger."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from lab import shift
from tools import watch_status as watch


class ReviewFlowTest(unittest.TestCase):
    def setUp(self):
        self.state = dict(items={}, selected=[], jobs={})

    def submit(self, ref, role, verdict='退回', end=None, state='done'):
        if ref not in self.state['items']:
            self.state['items'][ref] = {}
            self.state['selected'].append(ref)
        jobs = self.state['jobs']
        jobs[len(jobs)] = dict(subject=ref, kind=role, verdict=verdict, end=end, state=state)

    def test_missing_held_and_failed_reviews_take_precedence_over_idle(self):
        self.submit('a', 'expert')
        self.submit('a', 'review', state='held')
        self.submit('b', 'expert', state='blocked')
        self.submit('b', 'review', state='failed')
        self.submit('c', 'review')
        self.submit('d', 'expert', state='running')
        self.submit('d', 'review', state='queued')
        self.submit('a', 'oversight', state='failed')
        flow = watch.review_flow(self.state)
        self.assertEqual((flow['held'], flow['failed'], flow['missing']), (1, 1, 4))
        self.assertLess(flow['note'].index('待结算'), flow['note'].index('失败'))
        self.assertLess(flow['note'].index('失败'), flow['note'].index('缺审'))
        self.assertNotIn('保留空席', flow['note'])
        self.submit('a', 'review')
        self.submit('b', 'review')
        self.submit('b', 'expert')
        flow = watch.review_flow(self.state)
        self.assertEqual((flow['held'], flow['failed'], flow['missing']), (0, 0, 2))

    def test_missing_review_without_a_running_job_still_needs_attention(self):
        self.submit('a', 'expert')
        self.submit('a', 'expert')
        flow = watch.review_flow(self.state)
        self.assertEqual((flow['paired'], flow['missing']), (0, 1))
        self.assertIn('缺审', flow['note'])
        self.assertNotIn('保留空席', flow['note'])
        self.state['stop'] = True
        self.assertTrue(watch.review_flow(self.state)['note'].startswith('已停派'))

    def test_unresolved_dispute_is_not_a_missing_review_or_a_unanimous_return(self):
        self.submit('a', 'expert', '待证', 1)
        self.submit('a', 'review', '退回', 2)
        self.submit('a', 'resolve', state='failed')
        self.submit('b', 'expert', '可复验', 3)
        self.submit('b', 'review', '可复验', 4)
        flow = watch.review_flow(self.state)
        self.assertEqual((flow['paired'], flow['agreed'], flow['missing']), (2, 1, 0))
        self.assertEqual((flow['awaiting_resolution'], flow['failed']), (1, 1))
        self.assertIn('分歧', flow['note'])
        self.assertNotIn('保留空席', flow['note'])
        self.submit('a', 'resolve', '退回', 5)
        flow = watch.review_flow(self.state)
        self.assertEqual((flow['awaiting_resolution'], flow['failed']), (0, 0))
        self.assertEqual((flow['recent_paired'], flow['recent_returned']), (2, 0))
        self.assertIn('保留空席', flow['note'])

    def test_last_ten_use_the_second_receipt_and_ignore_undated_and_partial_pairs(self):
        # Insert a slow reviewer first. The latest pair has the earliest start.
        self.submit('slow', 'expert', '可复验', 1)
        self.submit('slow', 'review', '可复验', 100)
        for i in reversed(range(50)):
            self.submit(str(i), 'expert', end=i + 3)
            self.submit(str(i), 'review', end=i + 2)
        self.submit('partial', 'review', end=101)
        for end in (None, True, -1, float('nan'), float('inf')):
            self.submit(str(end), 'expert', end=end)
            self.submit(str(end), 'review', end=102)
        flow = watch.review_flow(self.state)
        self.assertEqual((flow['returned'], flow['paired'], flow['missing']), (55, 56, 1))
        self.assertEqual((flow['recent_paired'], flow['recent_returned']), (10, 9))
        self.assertIn('双方退回 9 份', flow['note'])
        self.submit('new', 'review', end=103)
        self.submit('new', 'expert', end=104)
        self.assertEqual(watch.review_flow(self.state)['recent_returned'], 9)

    def test_ten_consecutive_returns_remain_visible_after_an_earlier_agreement(self):
        for i in range(51):
            for role in ('expert', 'review'):
                self.submit(str(i), role, '退回' if i else '可复验', i+1)
        flow = watch.review_flow(self.state)
        self.assertEqual((flow['returned'], flow['paired']), (50, 51))
        self.assertEqual((flow['recent_paired'], flow['recent_returned']), (10, 10))
        self.assertIn('共同偏差', flow['note'])

    def test_fifty_returns_do_not_mask_an_unsettled_next_review(self):
        for i in range(50):
            for role in ('expert', 'review'):
                self.submit(str(i), role, end=i+1)
        self.submit('pending', 'expert', end=51)
        self.submit('pending', 'review', state='held')
        flow = watch.review_flow(self.state)
        self.assertEqual((flow['paired'], flow['returned'], flow['recent_returned']), (50, 50, 10))
        self.assertEqual((flow['held'], flow['missing']), (1, 1))
        self.assertNotIn('保留空席', flow['note'])
        self.assertLess(flow['note'].index('待结算'), flow['note'].index('最近 10 份'))
        self.assertIn('共同偏差', flow['note'])


class WatchStatusTest(unittest.TestCase):
    def setUp(self):
        lab = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(shift, "LAB", lab))
        self.enterContext(patch.object(watch, "time")).time.return_value = 10000
        self.folder = lab / "night-watch"
        self.folder.mkdir()
        self.grant = self.enterContext(patch.object(watch, "grant", return_value=(
            "active", lab, dict(start=9900, provider=dict(timeout=30)))))
        self.db = lab / "trial" / "lab.db"
        self.db.parent.mkdir()

    def save(self, name, **data):
        (self.folder / (name + ".json")).write_text(json.dumps(data))

    def test_qc_is_counted_separately_and_needs_a_live_registered_seat(self):
        root = shift.LAB / "cloud-trial"
        root.mkdir()
        (root / "office.json").touch()
        lease = dict(started=1, state="running", expires=11000, instance_id="vm")
        self.enterContext(patch.object(watch.cloud_office, "lease", return_value=(root, {}, lease)))
        qc = dict(id="resident/next-qc-0123456789abcdef/amodei", department="验证审计部",
                  state="running", start=9990, end=None)
        rows = [dict(qc, id="inbox/example/plan"), dict(qc, id="resident/next-pipe-test/amodei"),
                dict(qc, id="resident/next-qc-f/amodei"),
                dict(qc, id="resident/next-qc-0123456789abcdef/unknown"),
                dict(qc, id="resident/next-qc-aaaaaaaaaaaaaaaa/amodei", start=8000),
                dict(qc, id="resident/next-qc-bbbbbbbbbbbbbbbb/amodei", state="done", end=9999)]
        path = root / "mirror.json"
        path.write_text(json.dumps(dict(at=10000, sessions=rows)))
        self.assertEqual(watch.office_counts(10000)["qc"], 0)
        path.write_text(json.dumps(dict(at=10000, sessions=rows+[qc])))
        self.assertEqual(watch.office_counts(10000),
                         dict(inbox=1, research=1, qc=1, waiting=0, oldest=0))
        self.assertIsNone(watch.office_counts(10036))
        (root / "retired-qwen.json").touch()
        self.assertIsNone(watch.office_counts(10000))

    def ledger(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("""
                CREATE TABLE model_calls (id TEXT PRIMARY KEY, settled REAL);
                CREATE TABLE history (attempt TEXT, at REAL, outcome TEXT);
                INSERT INTO model_calls VALUES
                    ('director', 9990), ('review', NULL), ('other', 9999),
                    ('early', NULL), ('finished', NULL);
                INSERT INTO history VALUES
                    ('director', 9870, 'started'), ('director', 9990, 'done'),
                    ('review', 9980, 'started'), ('other', 9900, 'started'),
                    ('early', 9920, 'started'), ('finished', 9950, 'started');
            """)
        self.jobs = {
            "director": dict(kind="direct", state="done"),
            "review": dict(kind="review", state="running"),
            "early": dict(kind="expert", state="running"),
            "finished": dict(kind="blind", state="held", end=9960),
            "queued": dict(kind="expert", state="queued"),
        }

    def test_clips_window_and_counts_simultaneous_reviews_once_for_overlap(self):
        intervals = [(0, 170, "direct"), (120, 150, "review"), (130, 180, "expert"),
                     (125, 135, "oversight"), (180, 230, "review"), (160, 160, "expert"),
                     (0, 50, "direct"), (205, 220, "direct")]
        # 180 occupied seat-seconds over 100 seconds, including idle seats.
        self.assertEqual(watch.concurrency(intervals, 100, 200), dict(
            average=1.8, utilization=15.0, peak=4, overlap=50.0, seconds=100))
        touching = [(100, 120, "direct"), (120, 140, "review")]
        self.assertEqual(watch.concurrency(touching, 100, 200), dict(
            average=0.4, utilization=3.3, peak=1, overlap=0.0, seconds=100))

    def test_inflight_needs_fresh_heartbeat_matching_dispatch_and_timeout(self):
        self.ledger()
        self.save("guard", at=10000)
        for age, average, overlap in ((0, 1.5, 40), (59, 1.5, 40),
                                      (60, 1.0, 0), (-1, 1.0, 0)):
            with self.subTest(age=age):
                self.save("strong", key="active", at=10000-age, jobs=self.jobs, items={})
                result = watch.report()
                # 90 s settled + 10 s explicitly ended. Only fresh running jobs
                # add 20 s + 30 s (capped by timeout), with 10 s + 30 s overlap.
                self.assertEqual(result["average"], average)
                self.assertEqual(result["overlap"], overlap)
                self.assertEqual(result["seconds"], 100)
                self.assertEqual(result["peak"], 2)

    def test_missing_records_and_mismatched_grant_do_not_invent_measurements(self):
        self.assertIsNone(watch.report())
        self.grant.assert_not_called()
        self.save("guard", at=10000, checks=4)
        self.save("strong", key="previous", at=10000, jobs={}, items={})
        result = watch.report()
        self.assertTrue(result["online"])
        self.assertEqual(result["checks"], 4)
        self.assertNotIn("average", result)
        self.assertIn("无法核对强模型并发账本", result["alerts"])
        self.assertFalse(self.db.exists())

    def test_guard_and_source_freshness_are_independent(self):
        source = dict(name="ECCC", state="ok", count=2)
        good = dict(url="https://eccc.weizmann.ac.il/report/2026/1/")
        bad = dict(url="https://arxiv.org/report/2026/1/")
        for guard_age, scan_age, online, fresh in (
            (150, 2399, True, True), (151, 1, False, True),
            (-1, -1, False, False), (0, 2400, True, False), (0, None, True, False),
        ):
            with self.subTest(guard_age=guard_age, scan_age=scan_age):
                self.save("guard", at=10000-guard_age)
                scan = {} if scan_age is None else dict(at=10000-scan_age)
                self.save("references", sources=[source], items=[bad, good], **scan)
                result = watch.report()
                self.assertEqual(result["online"], online)
                self.assertEqual(result["sources"][0]["ok"], fresh)
                self.assertEqual("文献检索未取得近期回执" in result["alerts"], not fresh)
                self.assertEqual(result["items"], [good])

    def test_invalid_guard_timestamp_keeps_other_status_visible(self):
        self.save("references", at=9999, sources=[dict(name="ECCC", state="ok", count=2)])
        for bad in ("invalid", True, [], 10**30, None):
            with self.subTest(bad=bad):
                self.save("guard", at=bad, checks=4)
                result = watch.report()
                self.assertFalse(result["online"])
                self.assertEqual(result["checked"], "")
                self.assertEqual(result["checks"], 4)
                self.assertTrue(result["sources"][0]["ok"])

    def test_desk_dispatch_does_not_imply_overlap_with_director(self):
        self.ledger()
        self.save("guard", at=10000)
        self.jobs["early"]["lane"] = self.jobs["review"]["lane"] = "desk"
        self.save("strong", key="active", at=9900, jobs=self.jobs, items={})
        result = watch.report()
        self.assertEqual(result["overlap"], 0)
        self.assertIn("文献岗已提前派出 1 组双审。", result["actions"])
        self.assertNotIn("所长复盘期间", "".join(result["actions"]))
