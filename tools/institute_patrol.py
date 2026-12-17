"""Local operational checks. Never create tasks, relay text, or alter evidence."""
from collections import Counter, defaultdict
from datetime import datetime
from math import isfinite
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import director_model
import funding

INTERVAL = 120
FRESH_FOR = INTERVAL + 30
LA = ZoneInfo("America/Los_Angeles")
PUBLICATIONS = Path(__file__).resolve().parents[1] / "dashboard" / "updates.json"

# All public text originates here. A cloud report cannot prescribe an action.
ISSUES = {
    "proof_gap": ("warn", "P vs NP 尚无完整证明方案", "研究管理部", "核对候选命题与最终结论的关系，列清未证假设。", "核对独立复核证据。其他课题不计入在岗或证明进展。"),
    "model_flow": ("ok", "实分析新题正在处理", "理论研究部", "新题去重后分派推导，交稿后独立复审。", "核对每阶段实际回执。"),
    "intake": ("warn", "新课题队列缺少可领取任务", "平台工程部", "核对新课题、形式化和独立语义核对的交接。", "检查通过语义核对的新题回执与实际开工记录。"),
    "maintenance": ("unknown", "旧证明改写属于维护，停用状态待核对", "平台工程部", "核对维护批次的停用回执，不计研究在岗。", "核对同批次的停用时间和末次回报。"),
    "maintenance_leases": ("warn", "等待新课题入队", "平台工程部", "核对可领取的新题和在途推导。", "核对停用回执和租约释放记录。"),
    "leases": ("warn", "部分搜索席位已领取任务，进展待确认", "平台工程部", "核对任务心跳和租约，只有有效进展计入在岗。", "核对进展回报或租约回收记录。"),
    "pending_review": ("warn", "云机候选仍有未结复核", "验证审计部", "区分待复核和正在复核的候选，未结数量不计入研究在岗。", "核对独立复核回执和异常记录。"),
    "worker_pool": ("warn", "新题等待空闲研究席位", "平台工程部", "核对工作进程、主机负载、配额和等待时间。", "有持续积压和算力饱和证据时增开云机。"),
    "drained": ("warn", "本批云机搜索已结束", "主 Agent", "检查候选、失败与判停证据，准备不同前提的新题。", "发现新命题或未覆盖的验证目标后再派工。"),
    "search": ("ok", "云机 Lean 证明搜索进行中", "验证审计部", "逐项复核候选，释放的席位优先接收队列新题。", "查看有效回执和独立复核记录，不将重证计为新成果。"),
    "retired": ("warn", "旧云机已停用，数学研究零在岗", "主 Agent", "保留独立复核，停用重复管理调用。分类复查退稿依据，未达到验收条件的材料不得发布。", "跟踪新研究交付、独立核验与最终证明复核。运营审查单列。"),
    "expired": ("unknown", "云机租约已结束", "资源管理部", "保留已收回的材料，不续跑旧批次。", "核对新授权和实例心跳。"),
    "offline": ("unknown", "云机回报不可用", "平台工程部", "暂停判断在岗和空转，先核对租约与回报。", "收到租期内 35 秒以内的有效心跳。"),
    "telemetry": ("unknown", "共用队列状态不明", "平台工程部", "核对队列回报，保留独立的会话读数。", "队列和席位数均有效。"),
    "overdue": ("warn", "研究会话超时未结", "平台工程部", "核对原始回执，超时会话从在岗统计中剔除。", "同一会话取得终态，禁止重复派发。"),
    "queue": ("warn", "队列有待派项，常驻岗位空闲", "平台工程部", "核对派发器、岗位占用和待派项类别。共用队列也可能是质控任务。", "待派量下降或出现有效开工记录。"),
    "empty": ("warn", "研究零在岗，暂无候选初稿", "主 Agent", "合并重复管理检查，保留退稿和拦截原因。只接收有独立依据的新材料。", "先核对真实研究开工，再查新增交付和独立验收。"),
    "zero": ("warn", "云机研究零在岗", "主 Agent", "核对未派材料和交接记录。质控、交办和外部请求单列。", "云机出现有效研究会话并有后续交付。"),
    "review": ("warn", "双审存在缺件或分歧", "验证审计部", "按原稿核对缺件和待裁分歧，保留未结算预留。", "取得同稿两岗回执，分歧有独立结论。"),
    "stale": ("unknown", "审稿调度回报不可用", "平台工程部", "核查调度心跳、批次期限和停派标记。", "新鲜调度回报与本批账本一致。"),
    "backlog": ("warn", "有候选稿，审稿未启动", "验证审计部", "核对待派稿的授权、去重和暂缓原因，不重发旧请求。", "候选数下降且有审稿回执，或有明确判停依据。"),
    "low": ("warn", "云机研究低于 10 路", "主 Agent", "核对独立材料、空席和共同依赖，禁止重复派工补人数。", "检查新增交付和并行记录，不靠运营任务补足。"),
    "running": ("ok", "云机研究运行中", "质量督导部", "跟踪交付和审稿缺口，保留独立复核。", "按新回执核对，不将运行数计为成果。"),
}


def day_start(now):
    return datetime.fromtimestamp(now, LA).replace(hour=0, minute=0, second=0, microsecond=0)


def valid_time(t):
    return type(t) in (int, float) and isfinite(t) and 0 <= t < 253402300800


def papers(start, now):
    """Count first verified publications, independent of any personnel or scoring history."""
    try:
        first = {}
        for item in funding.read(PUBLICATIONS):
            if item.get("kind") not in ("论文发布", "论文修订"):
                continue
            href = item.get("href")
            if not isinstance(href, str) or not re.fullmatch(r"#[A-Za-z0-9_-]+", href):
                continue
            at = datetime.fromisoformat(item["at"])
            if at.tzinfo is None:
                return None
            checked = item["kind"] == "论文发布" and all(
                item.get(field) is True for field in ("independent", "lean_verified", "public_verified")
            )
            ident = href[1:]
            result = item.get("result_id", ident)
            if not isinstance(result, str) or not result.strip():
                result, checked = ident, False
            entry = at.timestamp(), checked, result.strip()
            first[ident] = min(first.get(ident, entry), entry)
        # Deduplicate before applying the day boundary so revisions cannot earn new credit.
        results = {}
        for ident, (at, checked, result) in first.items():
            entry = at, ident, checked
            results[result] = min(results.get(result, entry), entry)
        return sum(checked and start <= at <= now for at, _, checked in results.values())
    except (OSError, ValueError, TypeError, KeyError, OverflowError, AttributeError):
        return None


def deliveries(archive, lease, now):
    """Count completed resident sessions, including proposals and audits, never papers."""
    counts = Counter(row["id"] for row in archive["sessions"])
    times = []
    for row in archive["sessions"]:
        key = row["id"]
        a, b = row.get("start"), row.get("end")
        if (counts[key] == 1 and key.startswith("resident/") and not key.startswith(director_model.QC_PREFIX)
                and "/attempt/" not in key and row["state"] == "done" and isinstance(row.get("report"), str)
                and row["report"].strip() and valid_time(a) and valid_time(b)
                and lease["started"] <= a <= b <= min(now, archive["at"], lease["expires"])):
            times.append(b)
    return dict(completed=sum(t >= day_start(now).timestamp() for t in times),
                recent=sum(t > now - 3600 for t in times), last=max(times, default=None))


def pairs(state, start, now):
    """A pair belongs to the day its second receipt landed."""
    groups = defaultdict(lambda: defaultdict(list))
    selected = set(state["selected"])
    for job in state["jobs"].values():
        kind, ref = job.get("kind"), job.get("subject")
        if (ref in selected and kind in ("expert", "review") and job.get("state") == "done"
                and job.get("verdict") in ("退回", "待证", "可复验") and valid_time(job.get("end"))):
            groups[ref][kind].append(job)
    paired = returned = 0
    for group in groups.values():
        if len(group["expert"]) == len(group["review"]) == 1:
            a, b = group["expert"][0], group["review"][0]
            if start <= max(a["end"], b["end"]) <= now:
                paired += 1
                returned += a["verdict"] == b["verdict"] == "退回"
    return dict(paired=paired, returned=returned)


def issue(s):
    if s.get("focus") and not s["focus"]["plans"]:
        return "proof_gap"
    if (s.get("analysis") or {}).get("active"):
        return "model_flow"
    if s.get("experiments"):
        x = s["experiments"]
        queue = x.get("queue") or {}
        if x.get("maintenance"):
            if not x.get("stopped"):
                return "maintenance"
            return "maintenance_leases" if queue.get("busy") else "intake"
        if x["drained"]:
            return "drained"
        if not x["live"]:
            return "offline"
        if queue:
            # A lease may still lack a fresh progress event. Reviewing includes
            # both ready and leased reviews and says nothing about occupancy.
            if queue.get("busy", 0) > x["active"]:
                return "leases"
            if x["queued"] and x.get("seats") is not None and x["active"] < x["seats"]:
                return "worker_pool"
            if not x["queued"] and not x["active"] and queue.get("reviewing"):
                return "pending_review"
            if not x["queued"] and x["active"] < 10:
                return "intake"
        if not x["active"]:
            return "queue" if x["queued"] else "zero"
        return "low" if x["active"] < 10 else "search"
    if s.get("retired"):
        return "retired"
    if s.get("expired"):
        return "expired"
    if not s["vm_live"] or s["research"] is None:
        return "offline"
    if s.get("overdue"):
        return "overdue"
    if s.get("queued") is None:
        return "telemetry"
    if s["queued"] and not s["research"] and not s.get("qc"):
        return "queue"
    flow = s["flow"]
    if s["fresh"] and not s["paused"]:
        if flow["missing"] or flow.get("awaiting_resolution"):
            return "review"
        if flow["available"] and not s["pending"] and s.get("api") == 0:
            return "backlog"
        if not s["research"] and not s["queued"] and not flow["available"]:
            return "empty"
    if not s["research"]:
        return "zero"
    if not s["fresh"] or s["paused"]:
        return "stale"
    return "low" if s["research"] < 10 else "running"


def _number(value):
    return value if type(value) is int and 0 <= value <= 10**9 else None


def project(record):
    """Use only numeric fields and known issue codes from the private history."""
    item = record.get("patrol") or {}
    if not valid_time(record.get("at")) or item.get("code") not in ISSUES:
        return None
    level, status, owner, action, verify = ISSUES[item["code"]]
    last = item.get("last")
    when = datetime.fromtimestamp(last, LA).strftime("%m-%d %H:%M:%S") if valid_time(last) else ""
    fields = "research qc inbox api completed recent paired returned papers today_checks streak saved"
    from tools import pro_status, verification_sync
    import time
    pro = pro_status.read(time.time())
    cloud = verification_sync.display(time.time())
    if cloud and item['code']=='retired' and cloud.get("mode") == "on_demand":
        phase = cloud["state"]
        note = ("按需核验空闲" if phase == "idle" else "核验机启动中" if phase in ("creating", "booting")
                else "Lean 独立核验中" if cloud["live"] else "核验回执或释放状态待核对")
        status = "数学研究零在岗 · " + note
    elif cloud and item['code']=='retired':
        status = '数学研究零在岗 · 云端核验与采集单列' if cloud['live'] else '核验机回报过期 · 数学研究零在岗'
    return dict(level=level, status=status, owner=owner, action=action, verify=verify, pro=pro, cloud=cloud,
                last_delivery=when, day=day_start(record["at"]).date().isoformat(),
                escalated=item.get("escalated") is True, **{k: _number(item.get(k)) for k in fields.split()})


def advance(history, snapshot):
    now = snapshot["at"]
    code = issue(snapshot)
    streak = 1
    for row in reversed(history):
        if row["bucket"] != int(now // INTERVAL) - streak or row.get("code") != code:
            break
        streak += 1
    today = [r for r in history if r["at"] >= day_start(now).timestamp() and "code" in r]
    stats = {k: snapshot.get(k) for k in ("research", "qc", "inbox", "api", "completed", "recent",
                                         "last", "paired", "returned", "papers")}
    return dict(code=code, streak=streak, escalated=code not in ("running", "search", "model_flow") and streak >= 2,
                today_checks=len(today)+1, saved=sum(r.get("reused") is True for r in today)
                + int(snapshot.get("reused") is True), **stats)
