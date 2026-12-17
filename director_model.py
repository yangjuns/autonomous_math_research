"""Read historical office telemetry from disk without any cloud transport."""
import hashlib
import re
import time

import cloud_office
import resident_staff
from funding import read

QC_PREFIX = "resident/next-qc-"


def quality_post(row):
    """Require the actual registered seat and department, not a subject label."""
    if re.fullmatch(r"resident/next-qc-[0-9a-f]{16}/[a-z0-9-]+", row["id"]):
        return resident_staff.research_post(row)
    return None


def status(root=cloud_office.ROOT, now=None):
    now = time.time() if now is None else now
    if not (root / "office.json").exists():
        return dict(state="offline", sessions=[])
    folder, _, job = cloud_office.lease(root)
    path = folder / "mirror.json"
    data = read(path) if path.exists() else dict(at=0, sessions=[])
    active = (job["state"] == "running" and job.get("instance_id")
              and job["started"] <= data["at"] <= now + 5 and now - data["at"] <= 35)
    state = "expired" if now >= job["expires"] else "online" if active else "offline"
    if (folder / "retired-qwen.json").exists():
        state = "retired"
    return dict(state=state, at=data["at"], started=job["started"], expires=job["expires"], sessions=data["sessions"],
                key=job["key"])


def agents(root, now):
    info = status(root, now)
    for row in info["sessions"]:
        start, end = row["start"], row["end"]
        if end is None and (info["state"] != "online" or row["state"] != "running"):
            continue
        if end is None:
            state, label = "running", "工作中"
        elif row["state"] == "done":
            state, label = "done", "已交稿待核验"
        else:
            state, label = "attention", "中断或失败"
        ident = hashlib.sha256(f"office:{info['key']}:{row['id']}".encode()).hexdigest()[:8]
        qc = row["id"].startswith(QC_PREFIX)
        post = quality_post(row) if qc else resident_staff.research_post(row)
        if qc and not post:
            continue
        if post and end is None and not 0 <= now-start <= 1235:
            continue
        lead = row["department"] == "研究管理部" and not post
        agent = dict(id=ident, name="历史管理会话" if lead else "云端 "+ident[:4],
                   location="cloud_vm", model="Qwen3-4B", parent=None,
                   role="主 Agent" if lead else "子 Agent", department=row["department"],
                   work="review" if qc or row["department"] == "验证审计部" else "research",
                   task=row["subject"], state=state, status=label, start=start, end=end,
                   events=[[end or info["at"], label], [start, "云端会话开始"]])
        if post:
            agent.update(staff_id=post["id"], name=post["name"]+" · 虚拟",
                         department=post["department"], task=post["role"]+" · "+row["subject"])
            if qc:
                agent["qc"] = True
                if post["department"] == "效率部":
                    # The efficiency floor counts departments, not work labels.
                    agent["department"] = "质量督导部"
        yield agent
