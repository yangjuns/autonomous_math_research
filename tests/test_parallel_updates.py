"""Exercise the read-only projection of office telemetry onto research directions."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest

from lab.store import digest, encode
import research_updates as updates


class ParallelUpdates(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.base / ".lab/cloud-trial"
        plan = dict(agents=True, office=True, summary="private")
        key = digest(encode(plan))
        self.folder = self.root / key
        self.folder.mkdir(parents=True)
        self.job = dict(key=key, started=50, expires=200, decision="approved",
                        instance_id="123", state="running")
        self.write(self.root / "office.json", key)
        self.write(self.folder / "plan.json", plan)
        self.write(self.folder / "job.json", self.job)
        self.directions = {k: dict(label=k.upper(), next=k+"?", missing="gap")
                           for k in ("b", "a", "c", "d", "e", "f", "g")}

    def write(self, path, value):
        path.write_bytes(encode(value))

    def snapshot(self, *sessions, now=110, **metadata):
        self.write(self.folder / "mirror.json", dict(at=100, sessions=sessions, **metadata))
        return updates.parallel_updates(self.root, self.directions, now)

    def test_latest_stage_in_catalog_order_and_only_public_fields(self):
        result = self.snapshot(
            dict(id="audit/a", start=85, end=None, state="running"),
            dict(id="topic/a", start=60, end=84, state="done"),
            dict(id="topic/b", start=88, end=None, state="running", subject="private"),
            dict(id="topic/b/attempt/60", start=60, end=70, state="failed"),
            dict(id="audit/b", start=75, end=80, state="failed"),
            dict(id="topic/c", start=75, end=88, state="done", report="private"),
            dict(id="audit/d", start=75, end=90, state="done"),
            dict(id="topic/e", start=68, end=80, state="failed"),
            dict(id="audit/f", start=61, end=90, state="interrupted"),
            dict(id="inbox/g", start=66, end=None, state="running", subject="private"),
            dict(id="topic/unknown", start=75, end=None, state="running"),
            dict(id="topic/g/attempt/80", start=80, end=None, state="running"),
        )
        rows = result["rows"]
        self.assertTrue(result["online"])
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual([r["key"] for r in rows], list(self.directions))
        self.assertEqual([r["phase"] for r in rows], [
            "research", "audit", "submitted", "reviewed", "failed", "interrupted", "waiting"])
        self.assertEqual(set(rows[0]), {"key", "label", "phase", "started", "ended", "next"})
        self.assertEqual(datetime.fromisoformat(rows[1]["started"]).timestamp(), 85)
        self.assertIsNone(rows[1]["ended"])
        self.assertEqual(datetime.fromisoformat(rows[2]["ended"]).timestamp(), 88)
        self.assertEqual(datetime.fromisoformat(result["at"]).timestamp(), 100)

    def test_stale_or_expired_vm_does_not_count_as_working(self):
        rows = (dict(id="topic/b", start=88, end=None, state="running"),
                dict(id="audit/a", start=80, end=95, state="done"))
        self.assertTrue(self.snapshot(*rows, now=135)["online"])
        for now, change in [(136, {}), (110, {"expires": 110}), (110, {"state": "finished"})]:
            self.write(self.folder / "job.json", dict(self.job, **change))
            result = self.snapshot(*rows, now=now)
            self.assertFalse(result["online"])
            self.assertEqual([r["phase"] for r in result["rows"][:2]], ["stale", "reviewed"])

    def test_retirement_overrides_fresh_heartbeat_without_erasing_history(self):
        self.write(self.folder / "retired-qwen.json", {"at": 99})
        result = self.snapshot(
            dict(id="topic/b", start=88, end=None, state="running"),
            dict(id="audit/a", start=80, end=95, state="done"),
            dict(id="inbox/private/0", start=88, end=None, state="running"),
        )
        self.assertFalse(result["online"])
        self.assertEqual(result["duty"]["busy"], 0)
        self.assertEqual([r["phase"] for r in result["rows"][:2]], ["stale", "reviewed"])

    def test_duty_counts_only_active_inbox_work_with_fresh_lease(self):
        one = dict(id="inbox/private/0", start=88, end=None, state="running")
        old = dict(one, id="inbox/private/1/attempt/68")
        closed = dict(one, id="inbox/private/plan", end=87, state="done", start=70)
        first = self.snapshot(one, one, old, closed, dict(one, id="topic/a"))
        self.assertEqual(first["duty"]["busy"], 1)
        self.assertNotIn("private", json.dumps(first))
        two = self.snapshot(one, dict(one, id="inbox/private/1"))["duty"]
        self.assertEqual((two["slots"], two["busy"]), (2, 2))
        self.assertEqual(datetime.fromisoformat(two["expires"]).timestamp(), 200)
        stale = self.snapshot(one, now=136)["duty"]
        self.assertEqual((stale["slots"], stale["busy"]), (0, 0))

    def test_resident_pool_excludes_inbox_idle_slots_queue_and_past_attempts(self):
        self.write(self.folder / "job.json", dict(self.job, expires=1500))
        signal = dict(slots=10, queued=6)
        one = dict(id="resident/private", start=88, end=None, state="running")
        data = self.snapshot(one, one, dict(one, id="resident/second/analysis"),
                             dict(one, id="inbox/private/plan"), dict(one, id="topic/a"),
                             dict(one, id="resident/old/attempt/60"),
                             dict(one, id="resident/closed", end=90, state="done"),
                             dict(one, id="resident/failed", state="failed"),
                             dict(one, id="resident/before", start=49),
                             dict(one, id="resident/future", start=101), pool=signal)
        self.assertEqual(data["duty"]["busy"], 1)
        self.assertEqual(data["pool"], dict(signal, busy=2, until=datetime.fromtimestamp(300, updates.LA).isoformat()))
        self.assertNotIn("private", json.dumps(data))
        self.assertEqual(self.snapshot(pool=signal)["pool"]["busy"], 0)

    def test_pipeline_tasks_are_distinct_from_the_original_review(self):
        task = dict(id="resident/next-pipe-projection-1-audit/deligne", start=88,
                    end=None, state="running", subject="private")
        result = self.snapshot(task, task, dict(task, id=task["id"]+"-unknown"))
        self.assertEqual(result["active"], [dict(key="projection", number=2, stage="审稿",
                                                 label="变量消去", owner="deligne")])
        self.assertNotIn("private", json.dumps(result))
        self.assertFalse(self.snapshot(task, now=140)["active"])

    def test_operational_quality_uses_shared_slots_without_becoming_research(self):
        self.write(self.folder / "job.json", dict(self.job, expires=2000))
        signal = dict(slots=10, queued=3)
        qc = dict(id="resident/next-qc-1234567890abcdef/newton", department="效率部",
                  start=88, end=None, state="running", subject="private")
        result = self.snapshot(qc, qc, dict(qc, id=qc["id"]+"/attempt/70"),
                               dict(qc, id="resident/next-qc-bad/newton"),
                               dict(qc, department="其他", id=qc["id"].replace("newton","gowers")),
                               dict(qc, id=qc["id"].replace("1234","4321"), state="done", end=90),
                               pool=signal)
        self.assertEqual((result["pool"]["busy"], result["pool"]["qc"], result["pool"]["queued"]), (0, 1, 3))
        self.assertFalse(result["active"])
        self.assertTrue(all(row["phase"] == "waiting" for row in result["rows"]))
        self.assertNotIn("private", json.dumps(result))
        research = [dict(qc, id=f"resident/research/{i}") for i in range(10)]
        self.assertIsNone(self.snapshot(qc, *research, pool=signal)["pool"])
        self.assertIsNone(self.snapshot(qc, now=136, pool=signal)["pool"])

    def test_pool_fails_closed_on_bad_signal_lease_and_20_minute_cutoff(self):
        job = self.folder / "job.json"
        self.write(job, dict(self.job, expires=1311))
        signal = dict(slots=10, queued=0)
        self.assertIsNotNone(self.snapshot(pool=signal)["pool"])
        self.assertIsNone(self.snapshot(pool=signal, now=111)["pool"])
        self.assertIsNone(self.snapshot()["pool"])
        for bad in (None, {}, dict(signal, queued=True), dict(signal, queued=-1), dict(signal, slots=9)):
            self.assertIsNone(self.snapshot(pool=bad)["pool"])
        self.write(job, dict(self.job, expires=2000))
        self.assertIsNone(self.snapshot(pool=signal, now=136)["pool"])
        for change in (dict(instance_id=None), dict(decision="declined"), dict(state="finished")):
            self.write(job, dict(self.job, expires=2000, **change))
            self.assertIsNone(self.snapshot(pool=signal)["pool"])

    def reviewer(self):
        vm = updates.vm_reviewers
        self.directions = {"projection": dict(label="变量消去", next="下一步")}
        plan = dict(agents=True, reviewers=True, sessions=20, minutes=30,
                    problem_ids=list(vm.INPUT_IDS))
        batch = digest(encode(plan))
        folder = self.root / batch
        folder.mkdir()
        self.write(folder / "plan.json", plan)
        self.write(folder / "job.json", dict(self.job, key=batch, state="finished",
                                            started=86, ended=100, status="found"))
        self.write(folder / "sessions.json", dict(at=98, rows=[[0, 89, 2, 97, True]]))
        self.write(folder / "review-00.json", dict(index=0, problem_id=vm.INPUT_IDS[0],
                                                  critique="private", decision=vm.OPTIONS[0]))
        self.write(self.root / "current.json", batch)
        (self.base / "dashboard").mkdir()
        self.notes = self.base / "dashboard/direction_reviews.json"
        self.note = dict(batch=batch[:12], audit_end=85, verdict="待补", reason="缺少证明", other="private")
        self.write(self.notes, dict(projection=self.note))
        self.audit = dict(id="audit/projection", start=60, end=85, state="done")
        return folder

    def test_classification_requires_matching_audit_time_batch_and_receipt(self):
        folder = self.reviewer()
        result = self.snapshot(self.audit)
        row, = result["rows"]
        self.assertEqual((row["phase"], row["verdict"], row["reason"]), ("classified", "待补", "缺少证明"))
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(self.snapshot(self.audit, dict(self.audit, start=86, end=87))["rows"][0]["phase"], "reviewed")
        self.write(self.notes, dict(projection=dict(self.note, batch="not-this-job")))
        self.assertEqual(self.snapshot(self.audit)["rows"][0]["phase"], "reviewed")
        self.write(self.notes, dict(projection=self.note))
        self.write(folder / "review-00.json", dict(index=0, problem_id=updates.vm_reviewers.INPUT_IDS[1],
                                                  critique="private", decision=updates.vm_reviewers.OPTIONS[0]))
        self.assertEqual(self.snapshot(self.audit)["rows"][0]["phase"], "reviewed")
        news = list(updates.cloud_updates(self.root))
        self.assertEqual({r["kind"] for r in news}, {"独立验收", "云端调度"})
        self.assertNotIn("3-SAT", json.dumps(news))

    def test_accepting_requires_live_session_not_merely_an_approved_job(self):
        folder = self.reviewer()
        self.write(folder / "job.json", dict(self.job, key=folder.name, started=86))
        self.write(folder / "sessions.json", dict(at=98, rows=[[0, 89, 1, None, None]]))
        self.assertEqual(self.snapshot(self.audit)["rows"][0]["phase"], "accepting")
        self.assertEqual(self.snapshot(self.audit, now=134)["rows"][0]["phase"], "reviewed")
        self.write(folder / "job.json", dict(self.job, key=folder.name, decision="declined"))
        self.assertEqual(self.snapshot(self.audit)["rows"][0]["phase"], "reviewed")

    def test_unapproved_or_malformed_data_fails_closed(self):
        row = dict(id="topic/b", start=88, end=None, state="running")
        bad = self.snapshot(None, {}, dict(row, start=49), dict(row, start=101),
                            dict(row, state="done"), dict(row, end=89))
        self.assertEqual(bad["rows"][0]["phase"], "waiting")
        for changes in [dict(instance_id=None), dict(decision="declined"), dict(key="bad")]:
            self.write(self.folder / "job.json", dict(self.job, **changes))
            result = self.snapshot(row)
            self.assertFalse(result["online"])
            self.assertIsNone(result["at"])
            self.assertEqual(result["rows"][0]["phase"], "waiting")

    def test_feed_handles_missing_mirror_without_false_sat_experiment(self):
        (self.base / "docs").mkdir()
        dash = self.base / "dashboard"
        dash.mkdir()
        self.write(self.base / "docs/director.json", [dict(direction="a")])
        self.write(dash / "directions.json", self.directions)
        self.write(dash / "proof.json", dict(reviews=[]))
        self.write(dash / "updates.json", [])
        result = updates.feed(self.base)
        item, = result["items"]
        self.assertIn("历史记录", item["title"])
        self.assertNotIn("3-SAT", item["title"])
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(result["focus"], self.directions["a"])
        self.assertFalse(result["parallel"]["online"])
        self.assertEqual({r["phase"] for r in result["parallel"]["rows"]}, {"waiting"})

    def test_research_feed_does_not_require_an_appointment_or_a_legacy_log(self):
        docs = self.base / "docs"
        dash = self.base / "dashboard"
        dash.mkdir()
        self.write(dash / "directions.json", {"proof-front": self.directions["a"], **self.directions})
        self.write(dash / "proof.json", dict(reviews=[]))
        self.write(dash / "updates.json", [])
        self.assertEqual(updates.feed(self.base)["focus"], self.directions["a"])
        docs.mkdir()
        record = dict(at="2026-01-01T00:00:00+00:00", direction="b", tasks=[{"id": "private"}], result="新结论")
        self.write(docs / "research-log.json", [record])
        self.assertEqual(updates.feed(self.base)["focus"], self.directions["b"])
        self.write(docs / "director.json", [
            dict(record, at="2025-01-01T00:00:00+00:00", result="历史结论", direction="c", appointment={}),
            record,
        ])
        result = updates.feed(self.base)
        self.assertEqual(result["focus"], self.directions["b"])
        self.assertEqual([r["text"] for r in result["items"] if r["kind"] == "研究简报"],
                         ["新结论", "历史结论"])
        self.assertNotIn("private", json.dumps(result))
