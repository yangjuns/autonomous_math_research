import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import monitor
from lab.store import digest, encode
from tools import night_report as watch, watch_status


class NightReport(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.now = watch.START + 100

    def rows(self):
        rows = [dict(id=f"resident/next-pipe-projection-{stage}/{owner}", start=watch.START+i*2,
                     end=watch.START+i*2+1, state="done", report="private material")
                for i, (stage, owner) in enumerate([
                    ("0-solve", "gowers"), ("0-audit", "deligne"), ("2-propose", "newton"),
                    ("2-solve", "gowers"), ("2-audit", "deligne")])]
        rows[2]["report"] = "新前提：提出额外输入条件\n命题：是否能改进现有上界\n判停：若有反例则停止"
        return rows

    def report(self, rows):
        return "\n".join(watch.receipts(dict(sessions=rows, at=self.now), watch.START-20))

    def proof(self):
        return watch.proof_snapshot(dict(started="2026-12-14T00:00:00-08:00", reviews=[
            dict(at="2026-12-16T00:00:00-08:00", points=0, spent_nusd=1_000_000_000)]))

    def test_successor_requires_audit_and_ignores_restarts(self):
        rows = self.rows()
        out = self.report(rows + [rows[1], dict(rows[0], id=rows[0]["id"] + "/attempt/1")])
        self.assertIn("已收提题 1 份、推导 2 份、独立审稿 2 份", out)
        self.assertNotIn("private", out)
        rows[1]["start"] = rows[0]["start"]
        self.assertIn("审稿 0 份", self.report(rows))
        rows[1]["id"] = rows[1]["id"].replace("deligne", "gowers")
        self.assertIn("未匹配", self.report(rows))
        self.assertIn("提题 0 份", self.report(rows))

    def test_intake_summary_uses_verified_sequence_and_only_public_counts(self):
        path=self.root/'archive.json'
        rows=self.rows()
        def note(i):
            path.write_text(json.dumps(dict(sessions=rows,at=self.now)))
            return watch_status.intake_note(path,i,watch.START-20)
        self.assertIn('其中 1 份有后续交稿',note(1))
        self.assertNotIn('private',note(1))
        rows[2]['report']=rows[2]['report'].replace('若有反例则停止','缺失额外信息时中断')
        self.assertIn('判停关键词未匹配 1 份',note(2))
        self.assertIn('其中 0 份有后续交稿',note(2))
        rows[2]['report']='停'
        self.assertIn('主动判停 1 份',note(3))
        rows[2]['id']=rows[2]['id'].replace('newton','gowers')
        self.assertEqual(note(4),'')

    def test_stopped_handoff_cannot_unlock_a_successor(self):
        rows = self.rows()
        rows[2]["report"] = "停"
        self.assertIn("停止接力", self.report(rows))
        self.assertIn("推导 1 份、独立审稿 1 份", self.report(rows))
        rows = self.rows()
        rows[1]["report"] = "判停。"
        self.assertIn("提题 0 份", self.report(rows))

    def test_observed_and_rollback(self):
        record = dict(started="2026-12-14T00:00:00-08:00", reviews=[])
        for points in [2, 0]:
            record["reviews"].append(dict(at="2026-12-16T00:00:00-08:00", points=points,
                                          spent_nusd=1_000_000_000))
            out = "\n".join(watch.proof_lines(watch.proof_snapshot(record), {}))
            self.assertIn("1.00 天、0.50 美元" if points else "4.00 天、2.00 美元", out)
            self.assertIn("全程复核实测" if points else "高度不确定", out)

    def test_receipts_cutoff_and_empty_work(self):
        rows = self.rows()[:2]
        rows[0].update(start=watch.START-10, end=watch.START-5)
        self.assertIn("推导 0 份、独立审稿 1 份", self.report(rows))
        rows[1]["report"] = " "
        self.assertIn("审稿缺有效回执", self.report(rows))
        rows[1]["state"] = "failed"
        self.assertIn("失败或中断", self.report(rows))

    def test_telemetry_staleness_timeout_and_privacy(self):
        job = dict(started=watch.START-5000, expires=self.now+2000, state="running", instance_id=1)
        old = dict(self.rows()[0], start=self.now-1236, end=None, state="running")
        mirror = dict(at=self.now, sessions=[old], pool=dict(queued=10))
        archive = dict(mirror, inbox=[dict(state="queued", body="private body")])
        out = "\n".join(watch.health(job, mirror, archive, self.now))
        self.assertIn("研究在岗 0 人，运营质控在岗 0 人，共用队列排队 10 项，超时未结 1 项", out)
        self.assertNotIn("private", out)
        self.assertIn("人数未知", "\n".join(watch.health(job, mirror, archive, self.now+36)))

    def test_qc_counts_only_live_registered_posts_and_never_becomes_a_receipt(self):
        job = dict(started=watch.START, expires=self.now+2000, state="running", instance_id=1)
        qc = dict(id="resident/next-qc-1234567890abcdef/newton", department="效率部",
                  start=self.now-10, end=None, state="running", subject="private")
        sessions = [qc, dict(qc, id=qc["id"]+"/attempt/4"),
                    dict(qc, id="resident/next-qc-invalid/newton"),
                    dict(self.rows()[0], end=None, state="running")]
        mirror = dict(at=self.now, sessions=sessions, pool=dict(queued=2))
        out = "\n".join(watch.health(job, mirror, dict(mirror, inbox=[]), self.now))
        self.assertIn("研究在岗 1 人，运营质控在岗 1 人，共用队列排队 2 项", out)
        self.assertNotIn("private", out)
        completed = dict(qc, state="done", end=self.now, report="private")
        self.assertEqual(self.report([completed]), self.report([]))
        patrol = watch.patrol_lines(dict(online=True, checks=1, alerts=[], actions=[],
                                         vm=dict(inbox=0, research=0, qc=1, waiting=0, oldest=0)), [])
        self.assertIn("研究在途 0 路，运营质控在途 1 路", " ".join(patrol))

    def test_budget_and_external_calls(self):
        fin = dict(spent=watch.SPENT, held=watch.HELD, batches=[
            dict(kind="VM", at=watch.START-1, cap=watch.LIMIT),
            dict(kind="API", at=watch.START, cap=watch.LIMIT, spent=10, held=20, title="private")],
            institute={})
        out = "\n".join(watch.money(fin))
        self.assertIn("共 1 批", out)
        self.assertNotIn("告警", out)
        self.assertNotIn("private", out)
        key = "funding/" + "a"*64
        (self.root / key).mkdir(parents=True)
        (self.root / "shift-budget.json").write_text(json.dumps(dict(
            start=int(watch.START), end=self.now+1000, cap_nusd=watch.LIMIT, claims={key:watch.LIMIT})))
        operation = dict(operation="private", result="private", state="unverified")
        (self.root / key / "summary.json").write_text(json.dumps(dict(answers=[operation, operation])))
        out = "\n".join(watch.allocation(self.root, self.now, fin))
        self.assertIn("已返回 1/1", out)
        self.assertNotIn("private", out)
        fin["batches"][1]["cap"] += 1
        self.assertIn("超出合并上限", "\n".join(watch.money(fin)))
        self.assertIn("未对齐", "\n".join(watch.allocation(self.root, self.now, fin)))
        fin["batches"][1]["cap"] = None
        self.assertIn("上限缺失", "\n".join(watch.money(fin)))

    def test_accounting_without_summary_and_mixed_batches(self):
        claims = {}
        for cap in (780_000_000_000, 1_000_000_000):
            plan = dict(title="private", cap=cap)
            key = digest(encode(plan))
            claims["funding/" + key] = cap
            folder = self.root / "funding" / key / "trial"
            folder.mkdir(parents=True)
            (folder.parent / "plan.json").write_text(json.dumps(plan))
            (folder.parent / "decision.json").write_text(json.dumps(dict(
                state="approved", key=key, time=watch.START, cap=cap, automatic=True)))
            with closing(sqlite3.connect(folder / "lab.db")) as db, db:
                db.execute("CREATE TABLE model_calls (id TEXT PRIMARY KEY, cost INTEGER, bound INTEGER)")
                db.execute("INSERT INTO model_calls VALUES ('private', 123400000, 250000000)")
                db.execute("INSERT INTO model_calls VALUES ('unsettled', NULL, 250000000)")
        first, second = claims
        (self.root / "shift-budget.json").write_text(json.dumps(dict(
            start=int(watch.START), end=self.now+1000, cap_nusd=watch.LIMIT, claims=claims)))
        (self.root / second / "summary.json").write_text(json.dumps(dict(
            answers=[dict(operation="private", state="unverified", result="private")])))
        fin = monitor.finances(self.root, 0, 0, 0, now=self.now)
        self.assertEqual((fin["spent"], fin["held"]), (246_800_000, 500_000_000))
        out = "\n".join(watch.allocation(self.root, self.now, fin) + watch.money(fin))
        self.assertIn("API 累计登记 0.246800 美元", out)
        self.assertIn("未结算预留 0.500000 美元", out)
        self.assertNotIn("未对齐", out)
        self.assertIn("已返回 1/1", out)
        self.assertIn("另有 1 批按 API 账本统计，共 2 次调用记录", out)
        self.assertNotIn("缺完整汇总", out)
        self.assertNotIn("private", out)
        (self.root / first / "trial/lab.db").unlink()
        out = "\n".join(watch.allocation(self.root, self.now, None))
        self.assertIn("调用账本也无法读取", out)
        self.assertFalse((self.root / first / "trial/lab.db").exists())

    def test_extension_requires_exact_amount_tag_and_window(self):
        budget = dict(start=int(watch.START), end=watch.SHIFT_END, claims={},
                      cap_nusd=916_000_000_000, extension="pro-review-20261216")
        self.assertEqual(watch.shift_limit(budget), 916_000_000_000)
        for change in (dict(end=watch.SHIFT_END+1), dict(start=0), dict(extension="old"),
                       dict(cap_nusd=965_000_000_000), dict(cap_nusd=916_000_000_000.0)):
            self.assertIsNone(watch.shift_limit(dict(budget, **change)))
        del budget["extension"]
        self.assertIsNone(watch.shift_limit(budget))
        self.assertEqual(watch.shift_limit(dict(budget, cap_nusd=watch.LIMIT)), watch.LIMIT)

    def test_astra_extension_reports_settled_and_reserved_without_model_calls(self):
        plan = dict(provider=dict(model="gpt-6.3-astra"), cap=16_000_000_000, max_calls=20)
        key = digest(encode(plan))
        batch = self.root / "funding" / key
        (batch / "trial").mkdir(parents=True)
        budget = dict(claims={"funding/" + key:plan["cap"]})
        (self.root / "pro-review.json").write_text(json.dumps(key))
        (batch / "plan.json").write_text(json.dumps(plan))
        (batch / "decision.json").write_text(json.dumps(dict(key=key, state="approved", cap=plan["cap"])))
        path = batch / "trial/lab.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE model_calls(cost INTEGER, bound INTEGER)")
            db.executemany("INSERT INTO model_calls VALUES (?,?)", [(123_000_000, 250_000_000),
                                                                    (None, 250_000_000)])
        out = " ".join(watch.pro_lines(self.root, budget))
        self.assertIn("2 笔调用，登记 0.123000 美元，预留 0.250000 美元", out)
        self.assertNotIn(key, out)
        self.assertIn("告警", " ".join(watch.pro_lines(self.root, dict(claims={}))))
        path.unlink()
        self.assertIn("告警", " ".join(watch.pro_lines(self.root, budget)))
        self.assertFalse(path.exists())

    def test_retired_legacy_models_preserve_totals_no_false_disconnect(self):
        lab = self.root / ".lab"
        vm = lab / "cloud-trial" / "vm"
        vm.mkdir(parents=True)
        (lab / "night-watch").mkdir()
        key = "a"*64
        (lab / "strong-office.json").write_text(json.dumps(key))
        (lab / "night-watch/retired-carbon.json").write_text(json.dumps(
            dict(key=key, at=self.now, active=0)))
        job = dict(started=watch.START, instance_id=1, state="running", expires=self.now+500)
        (vm / "retired-qwen.json").write_text(json.dumps(
            dict(instance=1, at=self.now, active=0, model="Qwen3-4B")))
        (vm / "archive.json").write_text(json.dumps(dict(sessions=self.rows(), at=self.now)))
        (lab / "shift-budget.json").write_text(json.dumps(dict(
            start=int(watch.START), end=watch.SHIFT_END, claims={"funding/"+key:916_000_000_000},
            cap_nusd=916_000_000_000, extension="pro-review-20261216")))
        fin = dict(spent=watch.SPENT, held=watch.HELD, institute={}, batches=[
            dict(kind="API", at=watch.START, cap=916_000_000_000, spent=10, held=20)])
        with patch.object(watch.time, "time", return_value=self.now), \
             patch.object(watch, "local_api", return_value=dict(proof=self.proof(), finances=fin)), \
             patch.object(watch.cloud_office, "lease", return_value=(vm, {}, job)), \
             patch.object(watch, "strong_status", return_value=dict(spent=0.1234, cap=780, reserved=0.25)):
            out = watch.build(self.root, self.root)
        self.assertEqual(out.count("主动停用"), 2)
        self.assertIn("合并上限 916.00 美元", out)
        self.assertIn("历史批次上限不变", out)
        self.assertIn("预留 0.250000 美元", out)
        self.assertIn("已收提题 1 份", out)
        for text in ("超出合并上限", "回报过期", "回报失效", "private", key):
            self.assertNotIn(text, out)

    def test_two_minute_organization_patrol_hides_expired_readings(self):
        from tools import institute_patrol
        patrol = institute_patrol.project(dict(at=self.now, patrol=dict(
            code="zero", today_checks=3, saved=2, streak=2, escalated=True, research=0,
            qc=8, inbox=2, api=None, completed=18, recent=0, paired=4, returned=4, papers=1)))
        org = dict(online=True, rounds=10, at="06:45", patrol=patrol, priorities=[],
                   integrity=dict(total=4, verified=4, original=4),
                   delivery=dict(before=dict(n=0), after=dict(n=0)))
        data = dict(online=True, checks=4, alerts=[], actions=[], organization=org)
        out = " ".join(watch.patrol_lines(data, []))
        self.assertIn("每 2 分钟组织巡查，今日已查 3 次，跳过重复深审 2 次", out)
        self.assertIn("云机研究 0 路，运营质控 8 路，外部 API 未知。", out)
        self.assertIn("双方退回 4 份，已核验独立论文 1 篇", out)
        self.assertIn("已升级跟踪", out)
        org["online"] = False
        out = " ".join(watch.patrol_lines(data, []))
        self.assertIn("组织巡查回报已过期", out)
        self.assertNotIn("运营质控 8 路", out)

    def test_retired_report_counts_only_approved_ledger_and_no_opinions(self):
        from tools import strong_budget, strong_office
        key = "a" * 64
        decision = dict(state="approved", key=key, cap=strong_budget.CAP)
        (self.root / "decision.json").write_text(json.dumps(decision))
        with patch.object(strong_office, "grant", return_value=(key, self.root, dict(cap=strong_budget.CAP, max_calls=480))), \
                patch.object(strong_office, "ledger", return_value=(2, 400, 120, 0)), \
                patch.object(strong_office, "status", side_effect=AssertionError):
            self.assertEqual(watch.strong_status(), dict(spent=400/1e9, reserved=120/1e9, cap=strong_budget.CAP/1e9))
            (self.root / "decision.json").write_text(json.dumps(dict(decision, key="wrong")))
            with self.assertRaises(ValueError):
                watch.strong_status()

    def test_strong_costs_are_a_subset_and_astra_is_not_resident(self):
        fin = dict(spent=watch.SPENT+123_400_000, held=watch.HELD+250_000_000, institute={},
                   batches=[dict(kind="API", at=watch.START, cap=780_000_000_000,
                                 spent=123_400_000, held=250_000_000)])
        with patch.object(watch, "local_api", side_effect=[dict(proof=self.proof(), finances=fin)]), \
             patch.object(watch, "strong_status", return_value=dict(spent=0.1234, cap=780, reserved=0.25)):
            out = watch.build(self.root, self.root)
        self.assertIn("API 累计登记 80.143777 美元", out)
        self.assertIn("未结算预留 46.766960 美元", out)
        self.assertIn("批准上限合计 780.00 美元", out)
        self.assertIn("Gemini 4 Carbon", out)
        self.assertIn("历史批次 API 登记 0.123400 美元，预留 0.250000 美元", out)
        self.assertIn("不重复加总", out)
        self.assertIn("云机记录与备份", out)
        self.assertIn("Astra 用于本轮 Codex 工程复核，不计入常驻", out)
        self.assertNotIn("效率部云端在岗", out)

    def test_patrol_uses_live_root_only_and_requires_material(self):
        folder = self.root / ".lab/night-watch"
        folder.mkdir(parents=True)
        with patch.object(watch_status, "report") as report:
            with patch.object(watch, "BASE", self.root):
                self.assertEqual(watch.watch_lines(self.root), [])
            (folder / "guard.json").write_text("{}")
            self.assertEqual(watch.watch_lines(self.root), [])
            report.assert_not_called()

    def test_real_concurrency_and_last_five_changes_from_isolated_ledgers(self):
        lab = self.root / ".lab"
        folder = lab / "night-watch"
        folder.mkdir(parents=True)
        batch = lab / "funding" / "mock"
        (batch / "trial").mkdir(parents=True)
        with closing(sqlite3.connect(batch / "trial/lab.db")) as db, db:
            db.execute("CREATE TABLE model_calls (id TEXT, settled REAL)")
            db.execute("CREATE TABLE history (attempt TEXT, at REAL, outcome TEXT)")
            for op, start, end in (("direct", 20, 60), ("expert", 50, 90)):
                db.execute("INSERT INTO model_calls VALUES (?, ?)", (op, watch.START+end))
                db.execute("INSERT INTO history VALUES (?, ?, 'started')", (op, watch.START+start))
        (folder / "strong.json").write_text(json.dumps(dict(
            key="mock", at=self.now, items={}, jobs={op:dict(kind=op) for op in ("direct", "expert")})))
        (folder / "guard.json").write_text(json.dumps(dict(
            at=self.now, checks=8, alerts=["队列延迟"], actions=["已检查回执"], private="private",
            history=[dict(at=watch.START+i, text=f"变动 {i}") for i in range(6)])))
        lead = dict(title="Sample [test]", source="arXiv cs.CC", url="https://arxiv.org/abs/2612.12345",
                    topic="方向甲", known=False)
        (folder / "references.json").write_text(json.dumps(dict(
            at=self.now, sources=[dict(name=n, state="ok" if n!="ECCC" else "failed", count=3)
                                  for n in watch.literature_watch.SOURCES], total=13, fresh=4, matches=2,
            items=[lead, dict(lead, url="https://invalid.example/abs/123", title="private")])))
        (folder / "astra-status.json").write_text(json.dumps(dict(
            at=self.now, state="首次调用未通过，停派核对 429", active=0, raw="private")))
        grant = ("mock", batch, dict(start=watch.START))
        with patch.object(watch, "BASE", self.root), patch.object(watch.shift, "LAB", lab), \
             patch.object(watch_status, "grant", return_value=grant), \
             patch.object(watch.time, "time", return_value=self.now), \
             patch.object(watch, "strong_status", return_value=None), \
             patch.object(watch, "local_api", return_value=dict(proof=self.proof())):
            out = watch.build(self.root, self.root)
        self.assertIn("巡检在线，已检查 8 次", out)
        self.assertIn("平均并发 0.80 路，峰值 2 路，12 席利用率 6.7%", out)
        self.assertIn("同时进行 10.0 秒", out)
        self.assertIn("告警 · 队列延迟", out)
        self.assertIn("处置 · 已检查回执", out)
        self.assertNotIn("变动 0", out)
        self.assertEqual(out.count("变动 "), 5)
        self.assertLess(out.index("变动 5"), out.index("变动 1"))
        self.assertIn("5/6 个来源", out)
        self.assertIn("ECCC 无近期有效回报", out)
        self.assertIn("去重后共 13 条，本地文献库未收录 4 条，题名匹配研究方向 2 条", out)
        self.assertIn("[Sample &#91;test&#93;](https://arxiv.org/abs/2612.12345)", out)
        self.assertEqual(out.count("Astra 独立 API"), 1)
        self.assertIn("首次调用未通过，停派核对 429，回报时在途 0 路", out)
        self.assertIn("Astra 用于本轮 Codex 工程复核", out)
        self.assertNotIn("private", out)

    def test_patrol_offline_and_invalid_astra_are_not_active_calls(self):
        folder = self.root / ".lab/night-watch"
        folder.mkdir(parents=True)
        (folder / "guard.json").write_text(json.dumps(dict(at=watch.START, checks=3)))
        (folder / "astra-status.json").write_text(json.dumps(dict(
            at=watch.START, active=10, state="token=private")))
        with patch.object(watch, "BASE", self.root), patch.object(watch.shift, "LAB", self.root / ".lab"), \
             patch.object(watch.time, "time", return_value=watch.START+151):
            out = "\n".join(watch.watch_lines(self.root) + watch.astra_lines(self.root))
        self.assertIn("巡检回报过期或缺失", out)
        self.assertIn("无法核对强模型并发账本", out)
        self.assertIn("Astra 独立 API 回报异常", out)
        self.assertNotIn("平均并发", out)
        self.assertNotIn("在途 10 路", out)
        self.assertNotIn("private", out)

    def test_backup_coverage_and_drill_error_preserve_guard_format(self):
        (self.root / "local.json").write_text(json.dumps(dict(captured=self.now)))
        (self.root / "confirmed.json").write_text(json.dumps(dict(
            first=dict(captured=self.now-1000, covered=self.now-200),
            second=dict(captured=self.now-700, verified=self.now))))
        local, cloud = watch.backups(self.root, self.now)
        self.assertTrue(local.startswith("本地备份") and local.endswith("，正常。"))
        self.assertTrue(cloud.startswith("云端已确认") and cloud.endswith("，正常。"))
        self.assertIn(watch.stamp(self.now-200), cloud)
        self.assertTrue(watch.backups(self.root, self.now+100)[1].endswith("，延迟。"))
        self.assertTrue(watch.backups(self.root, self.now+400)[1].endswith("，异常。"))
        self.assertTrue(watch.backups(self.root, self.now-201)[1].endswith("，异常。"))
        (self.root / "drill.error").write_text("private")
        local, cloud = watch.backups(self.root, self.now)
        self.assertTrue(local.endswith("，正常。"))
        self.assertIn("恢复演练", cloud)
        self.assertFalse(cloud.endswith("，正常。"))
        self.assertNotIn("private", cloud)
        (self.root / "sync.error").touch()
        self.assertIn("同步、恢复演练", watch.backups(self.root, self.now)[1])
        (self.root / "confirmed.json").unlink()
        self.assertIn("恢复演练", watch.backups(self.root, self.now)[1])

    @patch.object(watch, "strong_status", return_value=None)
    @patch.object(watch, "local_api", return_value={})
    def test_offline_backup_and_atomic_publication(self, _, _office):
        (self.root / "dashboard").mkdir()
        record = dict(started="2026-12-14T00:00:00-08:00", reviews=[
            dict(at="2026-12-16T00:00:00-08:00", points=0, spent_nusd=1_000_000_000)])
        (self.root / "dashboard/proof.json").write_text(json.dumps(record))
        (self.root / "confirmed.json").write_text(json.dumps({"private": dict(captured=1)}))
        out = watch.build(self.root, self.root)
        self.assertIn("4.00 天、2.00 美元", out)
        self.assertIn("400.00 天、200.00 美元", out)
        self.assertIn("本地证明记录", out)
        self.assertIn("停用批次的费用明细暂时无法核对", out)
        self.assertIn("云端已确认备份", out)
        self.assertIn("异常", out)
        dest = self.root / "private" / "report.md"
        watch.publish(dest, out)
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        with patch.object(watch.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            watch.publish(dest, "interrupted")
        self.assertEqual(dest.read_text(), out)
        self.assertEqual(list(dest.parent.iterdir()), [dest])
