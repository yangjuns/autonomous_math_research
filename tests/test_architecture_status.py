"""Isolated architecture snapshot, including stale, partial and hostile records."""
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lab.store import Store, digest, encode
from tools import architecture_status as status


class ArchitectureStatusTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.lab = root / ".lab"
        self.watch = self.lab / "night-watch"
        self.vm = root / "vm"
        self.backup = root / "backup"
        for p in (self.watch, self.vm, self.backup):
            p.mkdir(parents=True)
        self.enterContext(patch.object(status.shift, "LAB", self.lab))
        self.enterContext(patch.object(status.backup, "STATE", self.backup))
        self.now = 1_800_000_000
        self.enterContext(patch.object(status.time, "time", return_value=self.now))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError("no network")))
        self.private = "https://private.invalid/path-of-inbox-or-secret"
        self.key = "e" * 64
        self.grant = dict(start=self.now - 900, expires=self.now + 3600)
        self.lease = dict(started=self.now - 9000, expires=self.now + 7200,
                          state="running", instance_id=self.private)
        self.enterContext(patch.object(status.cloud_office, "lease", return_value=(self.vm, {}, self.lease)))
        self.enterContext(patch.object(status.strong_office, "grant",
                                       return_value=(self.key, root, self.grant)))
        self.strong = dict(model=self.private, state="在线", active=2, standby=10, cap=780, spent=16.1,
                           reserved=4.5, roles=[dict(name="课题专家", active=2, completed=9),
                                                dict(name=self.private, active=8)],
                           latest=self.private, metrics=dict(cpu=49.4, diagnosis=self.private))
        self.strong_fn = self.enterContext(patch.object(status.strong_office, "status", return_value=self.strong))
        self.data = dict(vm=dict(inbox=1, research=2, waiting=3, oldest=20, note=self.private),
                         alerts=[self.private], items=[dict(url=self.private)],
                         flow=dict(paired=50, recent_paired=10, recent_returned=9, note=self.private))
        self.watch_fn = self.enterContext(patch.object(status.watch_status, "report", return_value=self.data))

    def write(self, path, **fields):
        status.funding.save(path, fields)

    def populate(self, age=0):
        instant = self.now - age
        self.write(self.watch / "guard.json", at=instant, checks=2, alerts=[self.private])
        self.write(self.watch / "references.json", at=instant, fresh=7, total=9, matches=2,
                   sources=[dict(name="ECCC", state="ok", count=2, href=self.private),
                            dict(name=self.private, state="ok", count=8)])
        self.write(self.watch / "strong.json", at=instant, key=self.key, jobs={})
        self.write(self.watch / "organization.json", at=instant, rounds=6, priorities=[self.private],
                   latest=dict(integrity=dict(total=50, verified=48, original=47, astra_control=True),
                               delivery=dict(before=dict(n=4, queue=5.5, url=self.private))))
        self.write(self.vm / "mirror.json", at=instant, pool=dict(slots=10, queued=4))
        self.write(self.vm / "archive.json", at=instant, sessions=[], inbox=[
            dict(id=self.key, kind="task", state="analyzed", reply=self.private),
            dict(id=self.private, kind="chat", state="analyzed", reply=self.private)])
        self.write(self.backup / "local.json", captured=instant-40, covered=instant, id=self.private)
        self.write(self.backup / "confirmed.json", old=dict(captured=instant-60), new=dict(captured=instant))

    def test_whitelist_and_live_queue_separation(self):
        self.populate()
        result = status.report()
        raw = json.dumps(result, ensure_ascii=False, allow_nan=False)
        for text in (self.private, self.key, str(self.lab), "https://", "instance_id", "latest"):
            self.assertNotIn(text, raw)
        watch = result["watch"]
        self.assertEqual(watch["sources"], [dict(name="ECCC", ok=True, count=2)])
        self.assertEqual(watch["alert_count"], 1)
        self.assertEqual(watch["flow"]["recent_returned"], 9)
        self.assertTrue(watch["online"] and watch["discovery_online"])
        self.assertEqual([watch["vm"][k] for k in ("inbox", "research", "waiting", "queued", "analyzed")],
                         [1, 2, 3, 4, 1])
        self.assertEqual(result["strong"]["spent"], 16.1)
        self.assertEqual(len(result["strong"]["roles"]), 4)
        self.assertEqual(result["review"]["delivery"]["before"]["n"], 4)
        self.assertTrue(result["review"]["integrity"]["astra_control"])
        self.assertEqual(result["backup"]["local"]["age"], 0)

    def test_independent_freshness_windows_and_lease_expiry(self):
        for age in (35, 36, 59, 60, 150, 151, 1080, 1081, 2399, 2400):
            with self.subTest(age=age):
                self.populate(age)
                result = status.report()
                self.assertEqual(result["watch"]["vm"]["online"], age <= 35)
                self.assertEqual(result["watch"]["vm"]["research"], 2 if age <= 35 else 0)
                self.assertEqual(result["strong"]["active"], 2 if age < 60 else 0)
                self.assertEqual(result["watch"]["online"], age <= 150)
                self.assertEqual(result["review"]["online"], age <= 150)
                self.assertEqual(result["watch"]["discovery_online"], age < 2400)
                self.assertEqual(result["watch"]["fresh"], 7)
        self.populate()
        self.grant["expires"] = self.lease["expires"] = self.now
        result = status.report()
        self.assertEqual(result["strong"]["active"], 0)
        self.assertEqual(result["strong"]["state"], "已到期")
        self.assertIsNone(result["watch"]["vm"]["queued"])

    def test_only_verified_idle_can_explain_a_zero_headcount(self):
        empty = dict(inbox=0, research=0, waiting=0, oldest=0)
        with patch.object(status.watch_status, "office_counts", return_value=empty) as counts:
            self.populate()
            self.assertIsNone(status.standby())  # queued research
            self.write(self.vm / "mirror.json", at=self.now, pool=dict(slots=10, queued=0))
            self.assertTrue(status.standby()["empty"])
            for field in ("research", "waiting", "inbox"):
                counts.return_value = dict(empty, **{field: 1})
                self.assertIsNone(status.standby())
            counts.return_value = empty
            self.write(self.vm / "mirror.json", at=self.now-36, pool=dict(slots=10, queued=0))
            self.assertIsNone(status.standby())

    def test_each_request_uses_one_scheduler_snapshot(self):
        self.populate()
        status.report()
        first = self.strong_fn.call_args.args[0]
        self.assertIs(self.watch_fn.call_args.args[0], first)
        self.populate(60)
        self.assertFalse(status.report()["strong"]["online"])
        self.assertIsNot(self.strong_fn.call_args.args[0], first)

    def test_heartbeat_during_read_and_inflight_during_stop(self):
        self.populate()
        start = self.now - .009
        self.assertTrue(status._strong(start)["online"])
        self.strong.update(state="已停派")
        stopped = status.report()["strong"]
        self.assertTrue(stopped["live"])
        self.assertFalse(stopped["online"])
        self.assertEqual((stopped["active"], stopped["standby"]), (2, 0))
        self.populate(60)
        self.assertFalse(status.report()["strong"]["live"])

    def test_vm_is_independent_of_reference_and_guard_read_failures(self):
        self.populate()
        self.watch_fn.side_effect = OSError()
        with patch.object(status.watch_status, "office_counts", return_value=self.data["vm"]):
            self.assertEqual(status.report()["watch"]["vm"]["research"], 2)

    def test_no_receipt_and_corrupt_sections_do_not_expose_guesses(self):
        self.watch_fn.side_effect = OSError(self.private)
        self.strong_fn.side_effect = ValueError(self.private)
        self.write(self.watch / "references.json", at=self.now, fresh=40, sources=[])
        self.write(self.watch / "organization.json", latest=dict(integrity=dict(astra_control=self.private)))
        result = status.report()
        self.assertFalse(result["watch"]["discovery_online"])
        self.assertIsNone(result["review"]["integrity"]["astra_control"])
        self.assertEqual(result["strong"]["state"], "无回报")
        self.assertIsNone(result["strong"]["spent"])
        self.assertEqual(result["astra"]["active"], 0)
        self.assertNotIn(self.private, json.dumps(result, allow_nan=False))

    def test_backup_replacement_failure_and_staleness(self):
        for age, expected in ((299, "正常"), (300, "延迟"), (600, "异常")):
            self.populate(age)
            self.assertEqual(status.report()["backup"]["cloud"]["state"], expected)
        self.populate()
        (self.backup / "sync.error").write_text(self.private)
        result = status.report()["backup"]
        self.assertEqual(result["cloud"]["state"], "异常")
        self.assertEqual(result["local"]["state"], "正常")
        self.assertNotIn(self.private, str(result))

    def test_astra_requires_original_inputs_and_receipts(self):
        check = status.astra_check
        plan = dict(questions=[q for _, q in check.CASES], expires=self.now + 100, cap=check.CAP)
        key = digest(encode(plan))
        receipt = dict(key=key, time=self.now - 90, state="approved",
                       expires=plan["expires"], cap=plan["cap"])
        folder = self.lab / "funding" / key
        s = Store(folder / "trial")
        status.funding.save(self.lab / check.POINTER, key)
        status.funding.save(folder / "plan.json", plan)
        status.funding.save(folder / "decision.json", receipt)
        with closing(s.db):
            s.freeze(check.LABEL, receipt)
            for i, (_, question) in enumerate(check.CASES):
                body = json.loads(check.api._body(check.PROMPT, dict(control=question)))
                body.update(max_output_tokens=check.RATE.max_tokens, reasoning={"effort": "medium"})
                proof = s.put(dict(digest=digest(encode(body))))
                text = json.dumps(dict(supported=check.EXPECTED[i], advice=self.private))
                answer = s.put(dict(model=check.RATE.model, text=text))
                s.sql("INSERT INTO model_calls(id,inputs,bound,cost,result,settled) VALUES(?,?,?,?,?,?)",
                      (digest(encode([key, i])), proof, check.RATE.bound, 100, answer, self.now-4))
            result = status.report()["astra"]
            self.assertEqual((result["state"], result["completed"], result["passed"]), ("已完成", 8, 8))
            self.assertNotIn(self.private, str(result))
            s.sql("UPDATE model_calls SET inputs='wrong' WHERE rowid=1")
            s.sql("UPDATE model_calls SET cost=NULL WHERE rowid=2")
            result = status.report()["astra"]
            self.assertEqual((result["passed"], result["held"], result["active"]), (6, 1, 0))
