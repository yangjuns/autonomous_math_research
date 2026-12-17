import fcntl
import json
import sqlite3
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import agent_monitor as monitor


class AgentMonitorTests(unittest.TestCase):
    def test_vm_job_does_not_create_agents_or_expose_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch("cloud_trial.view", return_value={"state": "running", "project": "secret"}):
                report = monitor.snapshot(root, root)
                self.assertEqual(report["vm_state"], "running")
                self.assertEqual(report["agents"], [])
                self.assertNotIn("secret", json.dumps(report))
            with patch("cloud_trial.view", side_effect=ValueError):
                report = monitor.snapshot(root, root)
                self.assertEqual(report["vm_state"], "unknown")
                self.assertIn("云 VM", report["unavailable"])

    def test_assigned_research_is_separate_from_review_and_support(self):
        for role in ("upper", "research", "efficiency_sat", "efficiency_strategy",
                     "efficiency_clique", "efficiency_graph", "efficiency_branch",
                     "efficiency_subset", "efficiency_circuit"):
            self.assertEqual(monitor.assignment(role), "research")
        for role in ("audit", "research_audit", "efficiency_audit"):
            self.assertEqual(monitor.assignment(role), "review")
        for role in ("ui_validation", "engineering", "resources", "forecast", "证明进度", ""):
            self.assertEqual(monitor.assignment(role), "other")

    def test_completed_duration_only_for_valid_intervals(self):
        task = dict(state="done", start=90, end=100)
        self.assertEqual(monitor.completed_duration(task, 100), 10)
        self.assertEqual(monitor.completed_duration(dict(task, start=99.9), 100), 1)
        for changes in (dict(state="attention"), dict(end=None), dict(start=None),
                        dict(end=101), dict(start=100), dict(start=101)):
            self.assertIsNone(monitor.completed_duration(dict(task, **changes), 100))

    def test_department_assignments(self):
        self.assertEqual(monitor.ROLES["quality"][0], "质量督导部")
        self.assertEqual(monitor.department("调整网站界面"), "UI 设计部")
        self.assertEqual(monitor.ROLES["forecast"][0], "预估部")
        self.assertEqual(monitor.department("新增证明完成时间预估"), "预估部")
        self.assertEqual(monitor.ROLES["ui_department"][0], "UI 设计部")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "codex"
        self.home.mkdir()

    def test_latest_turn_scope_and_activities(self):
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as db:
            db.executescript("""
                CREATE TABLE threads(id,name,agent_nickname,agent_path,model,thread_source,
                  updated_at,cwd,archived);
                CREATE TABLE thread_spawn_edges(child_thread_id,parent_thread_id);
                INSERT INTO thread_spawn_edges VALUES ('child','main');
            """)
            db.executemany(
                "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?)",
                [
                    (
                        "main",
                        "网页监控",
                        None,
                        None,
                        "model",
                        "user",
                        990,
                        str(self.root),
                        0,
                    ),
                    (
                        "child",
                        None,
                        "Dirac",
                        "/root/upper",
                        "model",
                        "subagent",
                        960,
                        str(self.root),
                        0,
                    ),
                    (
                        "old",
                        "核验",
                        None,
                        None,
                        "model",
                        "user",
                        100,
                        str(self.root),
                        0,
                    ),
                    ("other", "secret", None, None, "model", "user", 990, "/other", 0),
                    (
                        "hidden",
                        "secret",
                        None,
                        None,
                        "model",
                        "user",
                        990,
                        str(self.root),
                        1,
                    ),
                    (
                        "bot",
                        "secret",
                        None,
                        None,
                        "model",
                        "guardian_review",
                        990,
                        str(self.root),
                        0,
                    ),
                ],
            )
            db.commit()
        with closing(sqlite3.connect(self.home / "thread_history_1.sqlite")) as db:
            db.executescript("""
                CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status,started_at,completed_at);
                CREATE TABLE thread_items(thread_id,turn_id,rollout_ordinal,item_type,created_at_ms,item_json);
                INSERT INTO thread_turns VALUES
                    ('main','previous',0,'completed',200,400),
                    ('main','current',1,'inProgress',900,NULL),
                    ('child','task',0,'completed',920,960),
                    ('old','task',0,'inProgress',95,NULL),
                    ('other','task',0,'inProgress',920,NULL),
                    ('hidden','task',0,'inProgress',920,NULL),
                    ('bot','task',0,'inProgress',920,NULL);
                INSERT INTO thread_items VALUES
                    ('main','previous',1,'imageView',350000,'{}'),
                    ('main','current',1,'userMessage',900000,'{"text":"secret"}'),
                    ('main','current',2,'commandExecution',930000,'{"command":"secret"}'),
                    ('main','current',3,'fileChange',950000,'{"changes":[{"path":"dashboard/agents.js","diff":"secret"}]}'),
                    ('main','current',4,'agentMessage',980000,'{"text":"secret"}');
            """)
        result = list(monitor.codex_agents(self.root, self.home, 1000))
        self.assertEqual(len(result), 3)
        self.assertEqual({a["location"] for a in result}, {"local"})
        agents = {a["id"]: a for a in result}
        main, child, stale = (
            agents[monitor.short_id(k)] for k in ("main", "child", "old")
        )
        self.assertEqual(main["state"], "running")
        self.assertEqual(main["role"], "主 Agent")
        self.assertEqual(main["task"], "网页监控")
        self.assertNotIn("director", monitor.ROLES)
        self.assertEqual(main["work"], "other")
        self.assertEqual(main["department"], "平台工程部")
        self.assertEqual(child["parent"], main["id"])
        self.assertEqual(child["state"], "done")
        self.assertEqual(child["work"], "research")
        self.assertEqual(child["department"], "理论研究部")
        self.assertEqual(stale["state"], "attention")
        self.assertEqual(
            main["events"],
            [
                [980, "更新回复"],
                [950, "编辑Agent 监控页"],
                [930, "执行本地命令"],
                [900, "本轮开始"],
            ],
        )
        self.assertNotIn("secret", json.dumps(result))

    def test_missing_source_and_astra_lifecycle(self):
        root = self.root / ".lab/astra-100"
        root.mkdir(parents=True)
        log = root / "run.log"
        log.write_text(time.ctime() + " Waiting for local key\n")
        with (root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            snap = monitor.snapshot(self.root, self.home)
            self.assertEqual(snap["unavailable"], ["Codex"])
            self.assertEqual(snap["agents"][0]["status"], "等待密钥")
            self.assertEqual(list(self.home.iterdir()), [])
            with log.open("a") as out:
                out.write(time.ctime() + " astra-04 reserved USD 5\nrequest sent\n")
            agent = monitor.snapshot(self.root, self.home)["agents"][0]
            self.assertEqual(agent["state"], "running")
            self.assertEqual(agent["work"], "research")
            self.assertIn("下界", agent["task"])
            with log.open("a") as out:
                out.write("astra-05 request sent\n")
            self.assertEqual(monitor.snapshot(self.root, self.home)["agents"][0]["work"], "review")
        self.assertEqual(
            monitor.snapshot(self.root, self.home)["agents"][0]["status"], "已停止"
        )

    def test_live_astra_pause_reports_only_known_reasons(self):
        root = self.root / ".lab/astra-100"
        root.mkdir(parents=True)
        log = root / "run.log"
        paused = "Paused astra-03-r1 retry delay None\n"
        with (root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for code, expected in (
                ("rate_limit_exceeded", "请求速率受限"),
                ("slow_down", "请求速率受限"),
                ("credit_balance_exhausted", "预付余额已耗尽"),
                ("organization_spend_limit_exceeded", "组织支出已达上限"),
                ("organization_usage_limit_exceeded", "组织用量已达上限"),
                ("project_spend_limit_exceeded", "项目支出已达上限"),
                ("api_key_spend_limit_exceeded", "密钥支出已达上限"),
                ("secret_code", "具体原因待核实"),
                (["secret"], "具体原因待核实"),
            ):
                with self.subTest(code=code):
                    rejection = {"http_status": 429, "code": code, "type": "secret"}
                    log.write_text(f"Rejected {rejection}\n" + paused)
                    (agent,) = monitor.astra_agents(self.root, time.time())
                    self.assertEqual(agent["status"], "已暂停")
                    self.assertEqual(agent["events"][0][1], "HTTP 429，" + expected)
                    self.assertNotIn("secret", json.dumps(agent))
            for before in (
                "",
                "Rejected {'http_status': 429, 'code': 'slow_down'}\nother\n",
                "Rejected {'http_status': 503, 'code': 'slow_down'}\n",
                "Rejected invalid\n",
            ):
                log.write_text(before + paused)
                (agent,) = monitor.astra_agents(self.root, time.time())
                self.assertEqual(agent["events"][0][1], "等待恢复或重试")

    def funded_fixture(self):
        root = self.root / ".lab/funding"
        folder = root / ("b" * 64)
        trial = folder / "trial"
        trial.mkdir(parents=True)
        (root / "current.json").write_text(json.dumps(folder.name))
        (folder / "plan.json").write_text(
            json.dumps(
                {
                    "provider": {"model": "gemini"},
                    "questions": ["上界", "下界", "待处理"],
                    "files": "secret",
                }
            )
        )
        with closing(sqlite3.connect(trial / "lab.db")) as db:
            db.executescript("""
                CREATE TABLE research_attempts(operation,decision,role);
                CREATE TABLE history(attempt,at,outcome,seq);
                CREATE TABLE model_calls(id,settled);
                CREATE TABLE cohort_leases(operation,expiry);
                INSERT INTO research_attempts VALUES ('x','commit','independent'),('y',NULL,'independent');
                INSERT INTO history VALUES ('x',1,'started',1),('y',3,'started',2);
                INSERT INTO model_calls VALUES ('x',2),('y',NULL);
                INSERT INTO cohort_leases VALUES ('y',10);
            """)
        return folder

    def test_funded_only_dispatched(self):
        self.funded_fixture()
        result = list(monitor.funded_agents(self.root, 5))
        self.assertEqual([a["task"] for a in result], ["上界", "下界"])
        self.assertEqual([a["state"] for a in result], ["done", "running"])
        self.assertEqual([a["work"] for a in result], ["research", "research"])
        self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(
            list(monitor.funded_agents(self.root, 11))[1]["state"], "attention"
        )

    def test_funded_parallel_dispatch_preserves_question_numbers(self):
        folder = self.funded_fixture()
        (folder / "dispatch.json").write_text(json.dumps({"x": 2, "y": 0, "z": 1}))
        result = list(monitor.funded_agents(self.root, 5))
        self.assertEqual(
            [(a["name"], a["task"], a["state"]) for a in result],
            [("Gemini 03", "待处理", "done"), ("Gemini 01", "上界", "running")],
        )

    def test_bad_dispatch_never_guesses_serial_order(self):
        folder = self.funded_fixture()
        invalid = [None, [], {}, {"x": 1}]
        invalid.extend({"x": i, "y": 2} for i in (-1, 3, False, "0"))
        for data in invalid:
            with self.subTest(data=data):
                (folder / "dispatch.json").write_text(json.dumps(data))
                snap = monitor.snapshot(self.root, self.home)
                self.assertIn("Gemini", snap["unavailable"])
                self.assertEqual(snap["agents"], [])
