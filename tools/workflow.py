"""One short-lived projection shared by the home, architecture and people pages."""
import sqlite3
import time

import cloud_floor
import funding
from lab import shift
from lab.store import digest, encode
from tools import growth_study as study, review_integrity, verification_sync

ERRORS = review_integrity.ERRORS + (sqlite3.Error, ImportError)


def growth(now):
    """Read only calls backed by the approved grant and a matching input digest."""
    try:
        key = funding.read(shift.LAB / study.POINTER)
        folder, plan = funding.load(shift.LAB / "funding", key)
        receipt = funding.read(folder / "decision.json")
        root = folder / "trial"
        if not (receipt["key"] == key and receipt["state"] == "approved"
                and receipt["cap"] == plan["cap"] == study.CAP
                and plan["provider"]["model"] == study.RATE.model and plan["reasoning_effort"] == "max"
                and plan["expires"] == receipt["expires"] and plan["questions"] == list(study.TOPICS)):
            return None
        with review_integrity._ledger(root) as db:
            db.execute("BEGIN")
            spec, = db.execute("SELECT spec FROM claims WHERE id=? AND current=1", (study.GRANT,)).fetchone()
            if not study.api.ID.fullmatch(spec):
                return None
            grant = funding.read(root / "objects" / spec)
            if digest(encode(grant)) != spec or grant["decision"] != receipt:
                return None
            calls = {row[0]: row[1:] for row in db.execute("""
                SELECT m.id,m.inputs,m.cost,m.result,m.breach,m.settled,
                  (SELECT min(at) FROM history WHERE attempt=m.id AND actor=? AND outcome='started'),
                  (SELECT max(expiry) FROM cohort_leases WHERE operation=m.id AND cohort=?)
                FROM model_calls m""", (study.RATE.model, grant["cohort"]))}
        tally = dict(active=0, drafts=0, reviews=0, held=0, failed=0, spent=0,
                     at=receipt["time"], total=len(study.TOPICS), returned=0, tasks=[])
        for i in range(len(study.TOPICS)):
            draft = None
            for stage in ("draft", "audit"):
                op = study.operation(i, stage)
                if op not in calls:
                    break
                inputs, cost, result, breach, settled, start, expiry = calls.pop(op)
                proof = dict(request_sha256=digest(study._body(i, draft)), grant=key)
                if inputs != digest(encode(proof)) or not start or not receipt["time"] <= start <= now + 2:
                    return None
                tally["at"] = max(tally["at"], settled or start)
                if cost is None:
                    if not result and not breach and expiry and now < min(expiry, plan["expires"], start+study.RATE.timeout):
                        tally["active"] += 1
                        tally["tasks"].append(dict(index=i+1, stage=stage, at=start))
                    else:
                        tally["held"] += 1
                    break
                tally["spent"] += cost
                if (breach or not settled or not start <= settled <= now + 2 or not result
                        or not study.api.ID.fullmatch(result) or not 0 <= cost <= study.RATE.bound):
                    tally["failed"] += 1
                    break
                raw = (root / "objects" / result).read_bytes()
                item = study.parse(raw)
                if (digest(raw) != result or item.get("model") != study.RATE.model or item.get("error")
                        or item.get("usage", {}).get("cost_nusd") != cost or not item.get("text")):
                    tally["failed"] += 1
                    break
                reply = study.parse(item["text"])
                if stage == "draft":
                    draft = reply
                    tally["drafts"] += 1
                else:
                    tally["reviews"] += 1
                    tally["returned"] += not reply["claim"].strip().startswith("通过")
        tally["spent"] /= 1e9
        return None if calls else tally
    except ERRORS:
        return None


def actions(g, x, agents):
    if x and x.get("maintenance"):
        x = None
    if x and x["live"] and x["active"]:
        return (f'还有 {x["queued"]} 项排队，完成一项就补一项' if x["queued"] else "最后一组正在运行",
                "云端逐项复核候选证明，未通过的单列。")
    if x and not x["live"] and not x["drained"]:
        return "证明搜索回报已过期", "平台工程部核对云机连接，恢复前不计在岗。"
    if x and x["drained"] and not (g and g["active"]):
        return "本批已结束，待补充新命题", "主 Agent 拆分未解步骤，跳过已完成的题。"
    if x and x["live"] and not x["active"]:
        return "等待下一项有效进展回报", "平台工程部核对队列和任务心跳。"
    if agents is None and not x and not (g and g["active"]):
        return "云机研究状态待确认", "平台工程部核对本批回报，恢复前不计在岗。"
    if g and (g["held"] or g["failed"]):
        return f'有 {g["held"]+g["failed"]} 个异常请求，已停止补发', "审计部核稿，资源管理部查账。"
    if g and g["active"]:
        return "有限样本外推能否经得住异常值检验", "初稿到件即交另一个 Astra 会话找反例。"
    if g and g["reviews"]:
        if g["returned"]:
            return f'有 {g["returned"]} 份复审未明确通过', "验证审计部先核对争议点，再决定是否补证。"
        return "模型复审已结束，尚未独立验收", "验证审计部核对证明与反例，合格后再做 Lean 验证。"
    if agents:
        return "研究进行中，等待首份交付", "到件即送独立核验。"
    if g is None:
        return "部分研究状态无法确认", "平台工程部检查回报时间和账本连接。"
    return "当前没有新推导在运行", "主 Agent 核对未解决问题，排除重复后派工。"


def _public_batch(report):
    """Validate step counts before removing private per-question evidence."""
    from tools import capacity_review, separation_status

    if report is None:
        return None
    unknown = {"state": "unknown"}
    if not isinstance(report, dict) or report.get("state") not in ("ready", "active", "done", "stopped"):
        return unknown
    batch = report.copy()
    calls = batch.pop("calls", ())
    if batch.get("rejected"):
        # A refused audit already has a successful draft.
        if not isinstance(calls, (list, tuple)) or not all(isinstance(c, dict) for c in calls):
            return unknown
        refused = [c.get("stage") for c in calls if c.get("state") == "rejected"]
        if len(refused) != batch["rejected"] or any(s not in separation_status.STAGES.values() for s in refused):
            return unknown
        batch["rejected_audits"] = refused.count(separation_status.STAGES["audit"])
    if ("review_mode" in batch and (batch["review_mode"] != "final" or batch.get("independent") is not True)
            or not capacity_review.valid_question_counts(batch)):
        return unknown
    return {k: v for k, v in batch.items() if not k.endswith("_indices")}


def snapshot(now=None):
    now = time.time() if now is None else now
    g = growth(now)
    vm = verification_sync.display(now)
    try:
        agents = cloud_floor.count(now)
    except ERRORS:
        agents = None
    x = None
    try:
        from tools import experiment_status
        x = experiment_status.summary(verification_sync.ROOT, now)
        if x:
            x.update(done=x["delivered"], total=x["tasks"])
            # Retired office, one active search pool. Never add seats twice.
            if not x.get("maintenance"):
                agents = x["active"] if x["live"] or x["drained"] else None
        elif verification_sync.POINTER.exists():
            key = funding.read(verification_sync.POINTER)
            if study.api.ID.fullmatch(key) and (verification_sync.ROOT/key/"proof-pool.json").is_file():
                # New batch with no matching heartbeat, or rejected telemetry.
                agents = None
    except ERRORS:
        agents = None
        x = None
    record = {}
    try:
        record = funding.read(shift.LAB / "night-watch" / "organization.json")
        patrol = record["at"]
        if not -5 <= now-patrol <= 150:
            patrol = None
    except ERRORS:
        patrol = None
    from tools import analysis_status
    analysis = analysis_status.summary(now)
    from lab import mission
    focus=mission.focus(now)
    from tools import capacity_review, separation_status
    batch = _public_batch(separation_status.summary(now))
    from tools import hypothesis_status
    usage = hypothesis_status.shared_usage(batch, now)
    capacity = capacity_review.assess(now, batch, focus, x, pool=usage)
    try:
        from tools import study_cadence
        capacity["cadence"] = study_cadence.summary(now)
    except ERRORS:
        # An unavailable historical ledger must not hide live traffic.
        pass
    if patrol is not None:
        try:
            from tools.organization_advisor import propose
            history = record["history"]
            observed = history[-1]
            # Regenerate from numeric counters, never echo arbitrary stored text.
            last = observed.get("separation") or {}
            keys = ("first_sent","state","total","drafts","reviews","active","failed","held",
                    "inadmissible","oldest_inflight","last_receipt","independent","peak","review_mode")
            # Ignore transport heartbeats alone. Before the first send and
            # after the last call, 'at' distinguishes approvals and closures.
            if not last.get("active") or last.get("first_sent") is None:
                keys += ("at",)
            workers = capacity_review.worker_limit(last)
            if (observed["at"] == patrol and workers is not None
                    and workers == capacity_review.worker_limit(batch or {})
                    and all(last.get(k, 0) == (batch or {}).get(k, 0)
                            for k in ("rejected", "skipped", "rejected_audits",
                                      "intermediate", "early_finished", "cut_short"))
                    and all(last.get(k) == (batch or {}).get(k) for k in keys)):
                capacity["proposal"] = propose(history, patrol)
            from tools.engineering_review import assess
            cut = record.get("latest", {})
            if cut.get("at") == patrol and observed["at"] == patrol:
                measured = assess(patrol, (cut.get("capacity_review") or {}).get("cadence"),
                                  cut.get("delays"),cut.get("preparation"))
                if measured:
                    capacity["optimization"] = measured
        except ERRORS:
            pass
    blocker, step = focus["blocker"],focus["next"]
    return dict(focus=focus, separation=batch, capacity_review=capacity, analysis=analysis, at=now, online=bool(vm and vm["live"]), agents=agents, growth=g, experiments=x,
                blocker=blocker, next=step, patrol=patrol, cloud=vm)
