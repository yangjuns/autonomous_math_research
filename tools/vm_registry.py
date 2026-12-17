"""Read only the bounded, per-session telemetry of approved agent VM jobs."""

import hashlib
import math
import re


def _time(value):
    return type(value) in (int, float) and 0 <= value <= 10**12 and math.isfinite(value)


def validate(data, started, now, *, limit=10, max_calls=3):
    """Validate one complete snapshot. Stale snapshots retain their finished sessions."""
    if not isinstance(data, dict) or set(data) != {"at", "rows"}:
        return False
    at, rows = data["at"], data["rows"]
    if not all(map(_time, (started, at, now))) or not started <= at <= now:
        return False
    if type(rows) is not list or limit not in (10, 20) or len(rows) > limit:
        return False
    seen = set()
    for row in rows:
        if type(row) is not list or len(row) != 5:
            return False
        index, start, calls, end, success = row
        if type(index) is not int or not 0 <= index < limit or index in seen:
            return False
        seen.add(index)
        if not _time(start) or not started <= start <= at or type(calls) is not int or not 0 <= calls <= max_calls:
            return False
        if end is None:
            if success is not None:
                return False
        elif not _time(end) or not start <= end <= at or type(success) is not bool or (success and calls < 2):
            return False
    return True


def sessions(root, current, now):
    """Only the current lease may contribute live seats. Keep earlier completed trials."""
    import cloud_trial

    for path in root.glob("*/sessions.json"):
        key = path.parent.name
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            continue
        active = current and key == current.get("key")
        plan = cloud_trial._load(root, key)[1]
        if plan.get("agents") is not True:
            continue
        job = cloud_trial.read(path.parent / "job.json")
        if (job.get("key") != key or job.get("decision") != "approved"
                or not job.get("instance_id")
                or job.get("state") not in ("running", "finished", "inconclusive", "failed")):
            continue
        data = cloud_trial.read(path)
        max_calls = 2 if plan.get("reviewers") else 6 if plan.get("stress") else 5 if plan.get("diverse") else 3
        if not validate(data, job["started"], now, limit=plan.get("sessions", 10), max_calls=max_calls):
            raise ValueError("invalid VM telemetry")
        live = active and current["state"] == job["state"] == "running" and now - data["at"] <= 35
        for index, start, calls, end, success in data["rows"]:
            if end is None and not live:
                continue
            if end is None:
                state, status = "running", "工作中"
            elif success:
                state, status = "done", "已完成"
            else:
                state, status = "attention", "未完成"
            ident = hashlib.sha256(f"vm:{key}:{index}".encode()).hexdigest()[:8]
            if plan.get("reviewers"):
                task = f"交付验收 · {plan['labels'][index]}"
                department = "验证审计部"
            elif plan.get("overlap"):
                task = f"四段覆盖计数 · 环长 {12+index//4} · 重量 {2+index%4}"
                department = "效率部"
            elif plan.get("diverse"):
                label = ("整数平分 · 检测模数", "三维匹配 · 最大匹配", "图团 · 谱保持变换", "三染色 · 无三角形图", "奇偶查询 · 最小深度")[index%5]
                task = f"{label} · 第 {index//5 + 1} 组"
                department = "理论研究部" if index%5 in (1, 2, 4) else "效率部"
            else:
                task, department = f"3-SAT 切换策略第 {index + 1} 组", "效率部"
            yield dict(
                id=ident, name=f"Qwen {index + 1:02}", model="Qwen3-4B",
                department=department, role="子 Agent", location="cloud_vm", parent=None,
                task=task, work="review" if plan.get("reviewers") else "research",
                state=state, status=status, start=start, end=end,
                events=[[end or data["at"], f"{status} · 模型调用 {calls} 次"], [start, "云端会话开始"]],
            )
