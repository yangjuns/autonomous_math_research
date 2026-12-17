"""Synthetic heartbeat, grant and user-unit tests. No running service is contacted."""
from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab.store import encode
from tools import night_guard as guard, strong_budget, strong_office


class Guard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name)
        self.watch = self.lab / "night-watch"
        self.watch.mkdir()
        self.enterContext(patch.object(guard.shift, "LAB", self.lab))
        self.enterContext(patch.object(Path, "home", return_value=self.lab))
        self.run = self.enterContext(patch.object(guard.subprocess, "run"))
        self.api = self.enterContext(patch.object(guard.night_report, "local_api", return_value={}))
        self.enterContext(patch.object(guard.night_report, "BACKUPS", self.lab / "backups"))
        self.enterContext(patch("socket.create_connection", side_effect=AssertionError))
        self.now = guard.START + 1200
        self.clock = self.enterContext(patch.object(guard.time, "time", return_value=self.now))
        self.enterContext(patch.object(guard.time, "monotonic", return_value=10000))
        self.lease = dict(state="running", started=guard.START, instance_id=1, expires=guard.SHIFT["end"])
        self.enterContext(patch.object(guard.cloud_office, "lease", return_value=(self.lab, {}, self.lease)))
        self.status = self.enterContext(patch.object(guard, "unit_status", return_value={"ActiveState":"active"}))
        plan = dict(cap=strong_budget.CAP, max_calls=480)
        self.key = guard.digest(encode(plan))
        folder = self.lab / "funding" / self.key
        (folder / "trial").mkdir(parents=True)
        guard.funding.save(folder / "plan.json", plan)
        guard.funding.save(folder / "decision.json", dict(key=self.key, state="approved", cap=plan["cap"]))
        guard.funding.save(self.lab / "strong-office.json", self.key)
        guard.funding.save(self.lab / "shift-budget.json",
                           dict(guard.SHIFT, claims={"funding/" + self.key: plan["cap"]}))
        with closing(sqlite3.connect(folder / "trial/lab.db")) as db:
            db.execute("CREATE TABLE model_calls(id, inputs, bound, cost, breach DEFAULT 0)")
        guard.funding.save(self.watch / "retired-carbon.json", dict(key=self.key, active=0, at=self.now))
        self.save()
        self.enterContext(patch.dict(guard.UNITS, {guard.MONITOR: ("本机监控", guard.digest(b"unit"))}))
        unit = self.lab / ".config/systemd/user" / guard.MONITOR
        unit.parent.mkdir(parents=True)
        unit.write_bytes(b"unit")
        self.failed = dict(LoadState="loaded", UnitFileState="enabled", ActiveState="failed",
                           SubState="failed", Result="exit-code", MainPID="0", ExecMainCode="1",
                           ExecMainStatus="1", ExecMainExitTimestampMonotonic="9900000000",
                           Job="", NeedDaemonReload="no", FragmentPath=str(unit), DropInPaths="")

    def save(self):
        guard.funding.save(self.lab / "mirror.json", dict(at=self.now, sessions=[], pool={"queued":0}))

    def check(self):
        guard.main()
        return json.loads((self.watch / "guard.json").read_bytes())

    def test_single_attempt_then_cooldown_and_dedup(self):
        self.status.side_effect = lambda name: self.failed if name == guard.MONITOR else {"ActiveState":"inactive"}
        first = self.check()
        self.assertEqual(len(first["actions"]), 1)
        self.assertEqual(self.run.call_count, 1)
        self.assertEqual(self.run.call_args.args[0][-2:], ["start", guard.MONITOR])
        second = self.check()
        self.assertEqual(second["checks"], 2)
        self.assertEqual(second["actions"], [])
        self.assertEqual(first["history"], second["history"])
        self.assertEqual(self.run.call_count, 1)
        self.assertNotIn("secret", str(second))
        self.assertNotIn(self.key, str(second))
        self.assertNotIn("private", str(second))

    def test_active_manual_stops_untrusted_units_and_recent_exit(self):
        for changes in (dict(ActiveState="inactive"), dict(MainPID="77"), dict(Job="20"),
                        dict(SubState="running"), dict(ExecMainCode="2", ExecMainStatus="15", Result="signal"),
                        dict(UnitFileState="disabled"), dict(ExecMainExitTimestampMonotonic="9999000000"),
                        dict(DropInPaths="custom"), dict(NeedDaemonReload="yes"), dict(Result="success")):
            self.assertIsNone(guard.failure(guard.MONITOR, dict(self.failed, **changes), self.now))
        self.status.side_effect = [self.failed, {"ActiveState":"inactive"}, {"ActiveState":"inactive"}]
        self.assertFalse(self.check()["actions"])
        self.run.assert_not_called()

    def test_retired_models_do_not_hide_monitor_backup_and_budget_faults(self):
        guard.funding.save(self.watch / "retired-carbon.json", dict(key=self.key, active=0, at=self.now))
        guard.funding.save(self.lab / "retired-qwen.json",
                           dict(instance=1, model="Qwen3-4B", at=self.now, active=0))
        (self.lab / "mirror.json").unlink()
        shift = guard.shift.active()
        shift.update(extension="pro-review-20261216", cap_nusd=916_000_000_000)
        guard.funding.save(self.lab / "shift-budget.json", shift)
        self.status.side_effect = lambda name: self.failed if name == guard.STRONG else {"ActiveState": "active"}
        self.assertFalse(guard.recoverable(guard.STRONG, self.now))
        self.assertTrue(guard.recoverable(guard.MONITOR, self.now))
        out = self.check()
        self.assertFalse(out["empty"])
        self.assertIn("本机监控无有效心跳", out["alerts"])
        self.assertIn("备份延迟", str(out["alerts"]))
        for fragment in ("断线", "强模型", "服务未运行", "班次审批", "连续十分钟"):
            self.assertNotIn(fragment, str(out["alerts"]))
        self.api.return_value = dict(time=self.now, finances=dict(batches=[]))
        self.assertIn("班次审批与预算占用不一致", self.check()["alerts"])
        with patch.object(strong_office, "ledger", return_value=(1, 0, 0, 1)):
            self.assertIn("Carbon 停用批次的额度和账本不一致", self.check()["alerts"])
        shift["extension"] = "other"
        guard.funding.save(self.lab / "shift-budget.json", shift)
        self.assertIn("无法核对班次审批记录", self.check()["alerts"])
        self.run.assert_not_called()

    def test_retirement_wrong_batch_cannot_restart_or_mask_faults(self):
        guard.funding.save(self.watch / "retired-carbon.json", dict(key="other", active=0, at=self.now))
        guard.funding.save(self.lab / "retired-qwen.json",
                           dict(instance=2, model="Qwen3-4B", at=self.now, active=0))
        self.status.side_effect = lambda name: self.failed if name == guard.STRONG else {"ActiveState": "active"}
        out = self.check()
        self.assertIn("值守机租约或回执异常", out["alerts"])
        self.assertIn("Carbon 停用回执、授权或账本无法通过核对", out["alerts"])
        self.assertFalse(guard.recoverable(guard.STRONG, self.now))
        self.run.assert_not_called()
        guard.funding.save(self.watch / "retired-carbon.json", dict(key=self.key, active=0, at=self.now))
        self.status.side_effect = None
        self.assertIn("已停用但调度服务仍在运行", str(self.check()["alerts"]))

    def test_no_retired_service_start_even_if_retirement_marker_missing(self):
        (self.watch / "retired-carbon.json").unlink()
        self.status.side_effect = lambda name: self.failed if name == guard.STRONG else {"ActiveState":"active"}
        self.assertFalse(guard.recoverable(guard.STRONG, self.now))
        self.assertFalse(guard.recoverable(guard.MONITOR, self.now))
        self.assertIn("Carbon 停用回执缺失", str(self.check()["alerts"]))
        self.run.assert_not_called()

    def test_stopped_expired_and_budget_change(self):
        self.status.side_effect = lambda name: self.failed if name == guard.MONITOR else {"ActiveState":"inactive"}
        for flag in ("stop", "STOP"):
            (self.watch / flag).touch()
            self.assertFalse(self.check()["actions"])
            (self.watch / flag).unlink()
        self.clock.return_value = guard.SHIFT["end"]
        self.assertFalse(self.check()["actions"])
        self.clock.return_value = self.now
        guard.funding.save(self.lab / "shift-budget.json", dict(guard.SHIFT, claims={}, extension="other"))
        self.assertFalse(self.check()["actions"])
        self.run.assert_not_called()

    def test_monitor_startup_cannot_launch_pending_or_historical_jobs(self):
        for stage in ("pending", "approved", "running", "starting"):
            for module in (guard.funding, guard.cloud_trial):
                with patch.object(module, "view", return_value={"state":stage}):
                    self.assertFalse(guard.recoverable(guard.MONITOR, self.now))
        self.assertTrue(guard.recoverable(guard.MONITOR, self.now))
        self.run.assert_not_called()

    def test_held_receipt_and_breach_checked_without_dispatch(self):
        path = self.lab / "funding" / self.key / "trial/lab.db"
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        op = guard.digest(b"retired")
        bound = 500
        with db:
            db.execute("INSERT INTO model_calls(id,inputs,bound) VALUES(?,?,?)", (op, "test", bound))
        self.assertNotIn("额度和账本不一致", str(self.check()["alerts"]))
        with db:
            db.execute("UPDATE model_calls SET breach=1")
        self.assertFalse(self.check()["actions"])
        self.assertIn("额度和账本不一致", str(self.check()["alerts"]))
        self.assertEqual(db.execute("SELECT count(*) FROM model_calls").fetchone(), (1,))
        self.run.assert_not_called()

    def test_ambiguous_start_reply_and_history_bound(self):
        self.status.side_effect = lambda name: self.failed if name == guard.MONITOR else {"ActiveState":"inactive"}
        self.run.side_effect = guard.subprocess.TimeoutExpired("private service details", 5)
        before = dict(history=[dict(at=self.now-i, text="旧事件") for i in range(110)])
        guard.funding.save(self.watch / "guard.json", before)
        self.check()
        out = self.check()
        self.assertLessEqual(len(out["history"]), 100)
        self.assertNotIn("private service details", str(out))
        self.run.assert_called_once()

    def test_ten_minutes_empty_heartbeat_and_backup_flags(self):
        for _ in range(11):
            self.save()
            out = self.check()
            self.now += 60
            self.clock.return_value = self.now
        self.assertEqual(sum("连续十分钟" in t for t in out["alerts"]), 1)
        self.assertIn("备份延迟", str(out["alerts"]))
        self.assertIn("断线", str(self.check()["alerts"]))
        self.assertNotIn("连续十分钟", str(self.check()["alerts"]))
        self.run.assert_not_called()

    def test_qc_occupies_shared_pool_and_has_separate_timeout(self):
        row = dict(id="resident/next-qc-1234567890abcdef/newton", department="效率部",
                   state="running", start=self.now-12, end=None)

        def check(sessions, queued):
            guard.funding.save(self.lab / "mirror.json",
                               dict(at=self.now, sessions=sessions, pool=dict(slots=10, queued=queued)))
            alerts = []
            self.assertFalse(guard.machine(self.now, alerts))
            return alerts

        self.assertEqual(check([row], 0), [])
        self.assertEqual(check([row], 3), [])
        self.assertEqual(check([dict(row, start=self.now-1236)], 3), ["值守机质控会话已超时"])
        self.assertIn("岗位不符", str(check([dict(row, department="其他")], 0)))
        self.assertIn("共用队列", str(check([dict(row, id=row["id"]+"/attempt/1")], 1)))
        self.run.assert_not_called()

    def test_guard_lock_is_independent_of_literature_refresh(self):
        # The literature collector locks the directory for its entire network pass.
        with patch.object(guard.fcntl, "flock", wraps=guard.fcntl.flock) as lock:
            self.check()
        lock.assert_called_once()
        self.assertTrue((self.watch / "guard.lock").is_file())

    def test_unknown_balance_or_systemd_errors_disclose_no_details(self):
        self.status.side_effect = OSError("private body")
        self.api.return_value = {"time":self.now, "request":{"value":"secret"}}
        out = self.check()
        self.assertNotIn("private body", str(out))
        self.assertNotIn("secret", str(out))
        self.assertIn("预算申请尚未获批", str(out))
        self.run.assert_not_called()
