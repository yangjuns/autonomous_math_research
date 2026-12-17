"""Project-scoped, read-only data for the Agent monitor."""

import ast
import efficiency_team
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

BASE = Path(__file__).resolve().parent
CODEX = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
ROLES = {
    "engineering_sync": ("平台工程部", "修复云机回报交错与过期覆盖"),
    "ui_validation_refresh": ("验证审计部", "核对折叠历史与过期回报"),
    "ui_department_refresh": ("UI 设计部", "简化研究流程和停滞说明"),
    "ui_department_records": ("UI 设计部", "区分在岗与历史交付"),
    "operations": ("平台工程部", "迁移两分钟巡查和夜间报告"),
    "platform_pro": ("平台工程部", "限定运营审查模型和费用"),

    "performance": ("绩效部", "复核研究投入、交接与验收记录"),
    "forecast": ("预估部", "核算证明速度、预计用时和费用"),
    "quality": ("质量督导部", "核对用户要求与回归检查，跟踪返工"),
    "efficiency": ("效率部", "优化搜索与枚举"),
    "efficiency_sat": ("效率部", "对比 SAT 与分支搜索开销"),
    "efficiency_strategy": ("效率部", "优化核验瓶颈与停止条件"),
    "efficiency_clique": ("效率部", "检验团问题的图谱判据"),
    "efficiency_audit": ("效率部", "独立复核效率部实验"),
    "efficiency_graph": ("效率部", "检验图着色与回路构造"),
    "efficiency_branch": ("效率部", "检验分支搜索瓶颈"),
    "efficiency_subset": ("效率部", "核查子集和筛选条件"),
    "efficiency_circuit": ("效率部", "比较布尔电路构造"),
    "engineering_cloud": ("平台工程部", "云主机按次审批与回收"),
    "research_cloud": ("理论研究部", "搜索有限宽度消解反例"),
    "resources_scale": ("资源管理部", "设计百项任务并核验对照"),
    "efficiency_cloud": ("效率部", "核对云计算资源与用时"),
    "efficiency_resolution": ("效率部", "检验消解宽度的停止条件"),
    "efficiency_benchmark": ("效率部", "同输入全流程计时与结果核对"),
    "ui_department": ("UI 设计部", "界面设计与交互实现"),
    "ui_validation": ("验证审计部", "界面验证与适配"),
    "research_audit": ("验证审计部", "核验本所成果与证据"),
    "engineering": ("平台工程部", "工程实现与性能优化"),
    "engineering_preflight": ("平台工程部", "独立预检下一批候选题"),
    "engineering_release": ("平台工程部", "独立预检发布文件与声明"),
    "resources_cloud": ("资源管理部", "核对云端配额与已有授权"),
    "research_audit_counts": ("验证审计部", "独立复编计数定理与核验正文"),
    "efficiency_proof": ("效率部", "复核奇偶查询的共同支持"),
    "efficiency_algebra": ("效率部", "验证树形网络保留解的比例"),
    "efficiency_geometry": ("效率部", "构造局部一致但全局无解的公式"),
    "efficiency_tensor": ("效率部", "核查跨树求和与低秩逼近"),
    "efficiency_paper": ("效率部", "编写固定揭示数的计数短文"),
    "efficiency_spectral": ("效率部", "核查相邻度图的余谱判据"),
    "efficiency_threshold": ("效率部", "查找独立三元输出的共享反例"),
    "resources": ("资源管理部", "预算与资源核算"),
    "research": ("理论研究部", "数学推导与实验"),
    "upper": ("理论研究部", "推导宽度 5 的上界"),
    "lower": ("理论研究部", "改进宽度 5 的下界"),
    "construction": ("理论研究部", "研究下界构造与反例"),
    "guard": ("理论研究部", "研究守卫条件"),
    "rounding": ("理论研究部", "研究舍入上界"),
    "tensor": ("理论研究部", "研究张量构造"),
    "audit": ("验证审计部", "独立核查研究结果"),
}
# Only explicit assignments identify research work. A thread name may
# mention a proof while the actual task is maintaining a progress display.
def assignment(role):
    if role in {"audit", "research_audit", "efficiency_audit"}:
        return "review"
    if role in ROLES and ROLES[role][0] in {"理论研究部", "效率部"}:
        return "research"
    return "other"


DEPARTMENTS = (
    ("绩效部", "绩效部"),
    ("质量督导部", "质量督导部"),
    ("预估部|证明.*预估|研究所时速|forecast", "预估部"),
    ("3-SAT 分支|图三染色|哈密顿回路|团判别|子集和|布尔电路", "理论研究部"),
    ("效率部|研究提速|研究加速|efficiency", "效率部"),
    (r"界面|看板|网站|仪表盘|页面|前端|布局|dashboard|\bui\b", "UI 设计部"),
    ("监控|网站|网页|看板|界面|仪表盘|dashboard", "平台工程部"),
    (
        "性能|加速|瓶颈|并行|并发|测试|工程|backup|commit|implement|integrate",
        "平台工程部",
    ),
    ("审查|审计|核验|验证|复核|audit|review|verify", "验证审计部"),
    ("模型|预算|经费|资金|费用|支付|api|model", "资源管理部"),
    ("上界|下界|证明|构造|反例|引理|数学|bound|proof|sat", "理论研究部"),
)
ACTIVITY = {
    "commandExecution": "执行本地命令",
    "fileChange": "编辑项目文件",
    "webSearch": "检索资料",
    "imageView": "查看图片",
    "subAgentActivity": "协作调度",
    "dynamicToolCall": "调用工具",
    "mcpToolCall": "调用外部工具",
    "agentMessage": "更新回复",
}
STATES = {
    "inProgress": ("running", "工作中"),
    "completed": ("done", "已完成"),
    "failed": ("attention", "执行失败"),
    "interrupted": ("attention", "已中断"),
}


def department(task):
    for pattern, name in DEPARTMENTS:
        if re.search(pattern, task, re.IGNORECASE):
            return name
    return "研究管理部"


def short_id(value):
    return hashlib.sha256(value.encode()).hexdigest()[:8]


def label(value, default):
    if not value or re.search(
        r"sk-|AIza|token[=:]|password|密钥|[A-Za-z0-9_-]{32}", value, re.IGNORECASE
    ):
        return default
    return " ".join(value.split())[:100] or default


def readonly(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.25)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db


ACTION_TOPICS = {
    "dashboard/funding": "预算审批页",
    "dashboard/agents": "Agent 监控页",
    "dashboard/atlas": "学术文献页",
    "dashboard/road": "研究路线图",
    "dashboard/": "研究室网页",
    "agent_monitor.py": "监控接口",
    "monitor.py": "网页服务",
    "funding.py": "研究经费流程",
    "astra.py": "Astra 任务配置",
    "tests/": "测试用例",
    "proofs/": "形式化证明",
    "docs/WIDTH_": "宽度研究笔记",
    "docs/": "项目文档",
    "lab/": "实验控制程序",
    "tools/": "研究工具",
}


def action_label(kind, action, path, status, project):
    if status == "failed":
        return "操作未成功"
    if action in ("read", "edit") and path:
        target = Path(path)
        if target.is_absolute():
            try:
                target = target.relative_to(project)
            except ValueError:
                target = None
        if target and ".." not in target.parts:
            name = str(target)
            for prefix, topic in ACTION_TOPICS.items():
                if name.startswith(prefix):
                    return ("编辑" if action == "edit" else "查看") + topic
    return {"listFiles": "查看目录", "search": "搜索项目", "read": "查看文件"}.get(
        action, ACTIVITY[kind]
    )


def codex_agents(project, home, now):
    activity_types = json.dumps(list(ACTIVITY))
    # Select only display names, lifecycle and action metadata. No raw titles
    # (which can be the first prompt), messages, commands, diffs or tool output.
    with closing(readonly(home / "state_5.sqlite")) as db:
        db.execute(
            "ATTACH DATABASE ? AS history_db",
            ((home / "thread_history_1.sqlite").as_uri() + "?mode=ro",),
        )
        db.execute("BEGIN")
        rows = db.execute(
            """
            SELECT t.id,t.name,t.agent_nickname,t.agent_path,t.model,t.thread_source,
                   t.updated_at,e.parent_thread_id,h.turn_id,h.status,h.started_at,h.completed_at
            FROM threads t
            LEFT JOIN thread_spawn_edges e ON e.child_thread_id=t.id
            JOIN history_db.thread_turns h ON h.rowid=(
                SELECT rowid FROM history_db.thread_turns WHERE thread_id=t.id
                ORDER BY rollout_ordinal DESC LIMIT 1)
            WHERE t.cwd=? AND t.archived=0 AND t.thread_source IN ('user','subagent')
        """,
            (str(project),),
        )
        for row in rows:
            key = short_id(row["id"])
            sub = row["thread_source"] == "subagent"
            name = label(row["agent_nickname"], "Codex " + key[:4].upper())
            role = (row["agent_path"] or "").split("/")[-1]
            if role in ROLES:
                dept, task = ROLES[role]
            else:
                task = label(row["name"], label(role, "任务待命名"))
                dept = department(task)
            started, ended = row["started_at"], row["completed_at"]
            state, status = STATES.get(row["status"], ("attention", "状态未知"))
            if state == "running" and now - max(started, row["updated_at"]) > 600:
                state, status = "attention", "更新超时"
            events = []
            if ended:
                events.append([ended, "本轮" + status])
            actions = db.execute(
                """
                SELECT item_type,created_at_ms,
                    CASE item_type WHEN 'fileChange' THEN 'edit'
                        WHEN 'commandExecution' THEN json_extract(item_json,'$.commandActions[0].type') END,
                    CASE item_type WHEN 'fileChange' THEN json_extract(item_json,'$.changes[0].path')
                        WHEN 'commandExecution' THEN json_extract(item_json,'$.commandActions[0].path') END,
                    CASE WHEN item_type='commandExecution' THEN json_extract(item_json,'$.status') END
                FROM history_db.thread_items
                WHERE thread_id=? AND turn_id=? AND item_type IN
                  (SELECT value FROM json_each(?))
                ORDER BY rollout_ordinal DESC LIMIT 10
            """,
                (row["id"], row["turn_id"], activity_types),
            )
            for kind, stamp, action, path, result in actions:
                if stamp:
                    events.append(
                        [
                            stamp / 1000,
                            action_label(kind, action, path, result, project),
                        ]
                    )
            events.append([started, "本轮开始"])
            yield {
                "id": key,
                "work": assignment(role) if sub else "other",
                "name": name,
                "role": "子 Agent" if sub else "主 Agent",
                # This adapter observes sessions in the local Codex host's
                # database. Model inference may still use a remote provider.
                "location": "local",
                "parent": short_id(row["parent_thread_id"])
                if row["parent_thread_id"]
                else None,
                "model": label(row["model"], "未记录"),
                "department": dept,
                "task": task,
                "state": state,
                "status": status,
                "start": started,
                "end": ended,
                "events": events,
            }


ASTRA_STAGES = (
    "改进宽度 5 上界",
    "独立核查上界证明",
    "推导上界证书",
    "构造更强的下界",
    "复核下界构造",
    "缩小上下界差距",
    "审查证明与证书",
    "整理最终研究报告",
)

ASTRA_LIMITS = {
    "rate_limit_exceeded": "请求速率受限",
    "slow_down": "请求速率受限",
    "credit_balance_exhausted": "预付余额已耗尽",
    "organization_spend_limit_exceeded": "组织支出已达上限",
    "organization_usage_limit_exceeded": "组织用量已达上限",
    "project_spend_limit_exceeded": "项目支出已达上限",
    "api_key_spend_limit_exceeded": "密钥支出已达上限",
}


def astra_pause_action(previous):
    """Read only the immediately preceding rejection printed by astra.post."""
    fallback = "等待恢复或重试"
    if not previous.startswith("Rejected ") or len(previous) > 512:
        return fallback
    try:
        rejection = ast.literal_eval(previous.removeprefix("Rejected "))
    except (ValueError, SyntaxError, TypeError, RecursionError):
        return fallback
    if not isinstance(rejection, dict) or rejection.get("http_status") != 429:
        return fallback
    code = rejection.get("code")
    reason = ASTRA_LIMITS.get(code) if isinstance(code, str) else None
    return "HTTP 429，" + (reason or "具体原因待核实")


def controller_live(lock):
    # Observe the kernel's lock table without acquiring the controller's lock.
    info = lock.stat()
    target = f"{os.major(info.st_dev):02x}:{os.minor(info.st_dev):02x}:{info.st_ino}"
    return any(
        " FLOCK " in line and target in line.split()
        for line in Path("/proc/locks").read_text().splitlines()
    )


def astra_agents(project, now):
    root = project / ".lab/astra-100"
    log = root / "run.log"
    if not log.is_file():
        return
    live = controller_live(root / "lock")
    stamp = log.stat().st_mtime
    # Parse known events only. Do not send log lines or request data.
    lines = log.read_text().splitlines()
    last = lines[-1] if lines else ""
    stage = 1
    started = stamp
    for line in lines:
        if "Waiting for local key" in line:
            started = time.mktime(time.strptime(line[:24]))
        match = re.search(r"astra-0([1-8])\b", line)
        if match:
            stage = int(match[1])
    if last.startswith("Complete."):
        state, status, action = "done", "已完成", "研究结束，结论待核验"
    elif not live or (root / "STOP").exists() or last.startswith("Halted"):
        state, status, action = "attention", "已停止", "研究任务停止"
    elif "Waiting for local key" in last:
        state, status, action = "attention", "等待密钥", "等待本机密钥，尚未发起新请求"
    elif last.startswith("Paused"):
        state, status = "attention", "已暂停"
        action = astra_pause_action(lines[-2] if len(lines) > 1 else "")
    else:
        state, status, action = "running", "工作中", f"进行第 {stage} / 8 阶段"
    yield {
        "id": "astra",
        "work": "review" if stage in (2, 5, 7) else "other" if stage == 8 else "research",
        "name": "Astra",
        "role": "研究任务",
        "model": "gpt-6.3-astra",
        "department": department(ASTRA_STAGES[stage - 1]),
        "task": ASTRA_STAGES[stage - 1],
        "state": state,
        "status": status,
        "start": started,
        "end": None if live and state != "done" else stamp,
        "events": [[stamp, action], [started, "控制器启动"]],
    }


def batch_stats(tasks, request):
    # This measures overlap at the client. A provider may queue the requests.
    intervals = []
    for task in tasks:
        end = task["end"]
        if end is None and task["state"] == "running":
            end = float("inf")
        if end is not None and end > task["start"]:
            intervals.extend([(task["start"], 1), (end, -1)])
    active = peak = 0
    for _, change in sorted(intervals):
        active += change
        peak = max(peak, active)
    return dict(state=request["state"], total=len(request["questions"]),
                running=sum(a["state"]=="running" for a in tasks),
                completed=sum(a["state"]=="done" for a in tasks),
                waiting=sum(a["state"]=="attention" for a in tasks),
                unsent=max(0,len(request["questions"])-len(tasks)), peak=peak,
                verified=request.get("verified"), improved=request.get("improved"))


def witness_result(check):
    # An accepted finite construction is evidence for that one task only.
    if check.get("passed") is not True:
        return "没有通过本题的本地构造检查。"
    improved = check.get("improved") is True
    reason = "本机构造核验通过，" + ("严格改进对照值。" if improved else "达到对照值。")
    if type(check.get("baseline")) is int and type(check.get("value")) is int:
        reason += f"本题对照 {check['baseline']}，实测 {check['value']}。"
    return reason


def funded_agents(project, now, key=None):
    root = project / ".lab/funding"
    if key is None:
        if not (root / "current.json").exists():
            return
        key = json.loads((root / "current.json").read_bytes())
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid batch")
    folder = root / key
    path = folder / "trial/lab.db"
    if not path.is_file():
        return
    plan = json.loads((folder / "plan.json").read_bytes())
    questions = plan["questions"]
    summary = None
    if (plan.get("scale") or plan.get("policy")) and (folder / "summary.json").exists():
        summary = json.loads((folder / "summary.json").read_bytes())
    try:
        dispatch = json.loads((folder / "dispatch.json").read_bytes())
    except FileNotFoundError:
        # Before parallel dispatch, history order matched question order.
        dispatch = None
    else:
        if not isinstance(dispatch, dict):
            raise ValueError("invalid dispatch")
    with closing(readonly(path)) as db:
        rows = db.execute("""
            SELECT a.operation,a.decision,h.at,m.settled,c.expiry
            FROM research_attempts a JOIN model_calls m ON m.id=a.operation
            JOIN history h ON h.attempt=a.operation AND h.outcome='started'
            LEFT JOIN cohort_leases c ON c.operation=a.operation
            WHERE a.role='independent' ORDER BY h.seq
        """)
        for position, (op, decision, started, ended, expiry) in enumerate(rows):
            i = position if dispatch is None else dispatch.get(op)
            if type(i) is not int or not 0 <= i < len(questions):
                raise ValueError("invalid dispatch index")
            task = questions[i]
            if decision == "commit":
                state, status = "done", "已完成"
            elif decision == "stop":
                state, status = "attention", "执行失败"
            elif expiry and expiry > now:
                state, status = "running", "工作中"
            else:
                state, status = "attention", "待核实"
            events = [[started, "发起独立研究请求"]]
            if ended:
                events.insert(
                    0, [ended, "本轮返回，结果待核验" if state == "done" else status]
                )
            if state == "done" and ended and summary:
                if summary["answers"][i].get("operation") != op:
                    raise ValueError("check belongs to another request")
                events[0][1] = witness_result(summary["checks"][i])
            yield {
                "id": short_id(op),
                "source": "Gemini",
                "work": "research",
                "name": f"Gemini {i + 1:02}",
                "role": "研究任务",
                "model": label(plan["provider"]["model"], "Gemini"),
                "department": department(task),
                "task": label(task, "独立研究"),
                "state": state,
                "status": status,
                "start": started,
                "end": ended,
                "events": events,
            }


# Role strings in previously signed API jobs are part of their evidence.
STRONG_DEPARTMENTS = {
    "所长": "研究管理部",
    "部门督导": "质量督导部",
    "课题专家": "理论研究部",
    "独立复核": "验证审计部",
}


def strong_agents(project, now):
    """Only show live API requests corroborated by both the scheduler and its ledger."""
    lab = project / ".lab"
    pointer = lab / "strong-office.json"
    watch = lab / "night-watch/strong.json"
    if not pointer.is_file() or not watch.is_file():
        return
    import funding
    from lab.store import digest, encode
    from tools import strong_budget

    status = funding.read(watch)
    at, jobs = status["at"], status["jobs"]
    if type(at) not in (int, float) or not 0 <= now - at < 60 or not isinstance(jobs, dict):
        return
    key = funding.read(pointer)
    if status.get("key", key) != key:
        return
    folder, plan = funding.load(lab / "funding", key)
    decision = funding.read(folder / "decision.json")
    shift = funding.read(lab / "shift-budget.json")
    path = folder / "trial/lab.db"
    if not (decision["key"] == key and decision["state"] == "approved"
            and decision["automatic"] is True and decision["auto_start"] is True
            and isinstance(shift["claims"], dict)
            and decision["cap"] == plan["cap"] == shift["claims"].get("funding/" + key)
            and plan["shift"] == {k: shift[k] for k in ("start", "end", "cap_nusd")}
            and plan["start"] <= decision["time"] <= at <= now < plan["expires"] == decision["expires"]
            and path.resolve() == path and path.is_file()):
        return
    with closing(readonly(path)) as db:
        rows = db.execute("""
            SELECT m.id,h.at,l.cohort,g.spec
            FROM cohort_leases l JOIN model_calls m ON m.id=l.operation
            JOIN research_attempts a ON a.operation=m.id AND a.plan=l.plan
            JOIN history h ON h.attempt=m.id AND h.outcome='started'
            JOIN claims g ON g.id=? AND g.current=1
            WHERE a.role='research' AND a.decision IS NULL AND l.expiry>?
              AND m.bound>0 AND m.result IS NULL AND m.cost IS NULL AND m.settled IS NULL
              AND h.at BETWEEN ? AND ? AND h.actor=?
            GROUP BY m.id HAVING count(*)=1 ORDER BY h.at
        """, (strong_budget.GRANT, now, decision["time"], now, plan["provider"]["model"]))
        for op, started, cohort, spec in rows:
            job = jobs.get(op)
            if (not isinstance(job, dict) or job.get("state") != "running"
                    or not strong_budget.ID.fullmatch(op)
                    or type(job.get("start")) not in (int, float)
                    or not plan["start"] <= job["start"] <= at
                    or spec != digest(encode(dict(decision=decision, cohort=cohort)))):
                continue
            # Never copy the scheduler's subject, prompt, answer or job object.
            role = job.get("role")
            if not isinstance(role, str) or role not in STRONG_DEPARTMENTS:
                continue
            yield dict(id=short_id(op), source="strong_office", location="external_api",
                       work="other", name="Gemini · " + role, role="研究任务", office_role=role,
                       model=label(plan["provider"]["model"], "Gemini"),
                       department=STRONG_DEPARTMENTS[role], task=role + " · 外部 API 请求",
                       state="running", status="请求中", start=started, end=None,
                       events=[[started, "已登记外部 API 请求，等待返回"]])


def completed_duration(agent, now):
    if agent["state"] != "done" or agent["end"] is None or agent["start"] is None:
        return None
    if agent["start"] < agent["end"] <= now:
        return max(1, round(agent["end"] - agent["start"]))
    return None


def snapshot(project=BASE, home=CODEX):
    now = time.time()
    agents, warnings = [], []
    for source, records in (
        ("Codex", codex_agents(project, home, now)),
        ("Astra", astra_agents(project, now)),
        ("Gemini", funded_agents(project, now)),
        ("常驻 API", strong_agents(project, now)),
    ):
        try:
            agents.extend(list(records))
        except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, IndexError):
            warnings.append(source)
    # A lease by itself never creates a seat. Only actual session heartbeats do.
    vm_state = "unknown"
    root = project / ".lab/cloud-trial"
    try:
        import cloud_trial
        from tools import vm_registry
        trial = cloud_trial.view(root)
        vm_state = trial["state"] if trial else "idle"
        agents.extend(list(vm_registry.sessions(root, trial, time.time())))
        import director_model
        agents.extend(director_model.agents(root, now))
        if director_model.status(root, now)["state"] == "online":
            vm_state = "running"
    except (OSError, ValueError, KeyError, TypeError):
        warnings.append("云 VM")
    try:
        from tools.experiment_status import sessions
        seen = {(a["id"], a["end"]) for a in agents}
        for agent in sessions(root, now):
            if agent["state"] == "running":
                vm_state = "running"
            turn = agent["id"], agent["end"]
            if turn not in seen:
                agents.append(agent)
                seen.add(turn)
    except (OSError, ValueError, KeyError, TypeError):
        warnings.append("云端实验")
    for agent in agents:
        agent["duration_seconds"] = completed_duration(agent, now)
    efficiency_team.roster(agents)
    batch = None
    if "Gemini" not in warnings:
        try:
            import funding
            request = funding.view(project / ".lab/funding")
            if request:
                tasks = [a for a in agents if a.get("source") == "Gemini"]
                batch = batch_stats(tasks, request)
        except (OSError, ValueError, KeyError, TypeError):
            warnings.append("审批状态")
    return {"time": now, "agents": agents, "unavailable": warnings, "vm_state": vm_state,
            "batch": batch}
