"""Two-minute operational review. No network, model calls, grants or proof updates."""
from collections import Counter
import fcntl
import sqlite3
import time

import cloud_office
import funding
from research_updates import resident_activity
from lab import shift
from tools import night_report, strong_office, watch_status, institute_patrol as patrol, pro_status
from tools.capacity_review import valid_question_counts, worker_limit
from lab.store import digest, encode

INTERVAL=patrol.INTERVAL
ERRORS=(OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, sqlite3.Error)


def inspect(state, folder, archive, lease, mirror, now, *, prior=None, retired=False):
    from tools.review_integrity import audit
    intake=Counter()
    night_report.receipts(archive,lease['started'],intake)
    flow=watch_status.review_flow(state)
    checks=prior if prior is not None else audit(state,folder,archive)
    live=(not retired and lease['state']=='running' and lease['started']<=mirror['at']<=now+5
          and now-mirror['at']<=35 and now<lease['expires'])
    research,qc=resident_activity(mirror['sessions'],lease['started'],mirror['at'],now)
    inbox=len({r['id'] for r in mirror['sessions'] if r['id'].startswith('inbox/')
               and '/attempt/' not in r['id'] and r['state']=='running' and r.get('end') is None
               and lease['started']<=r['start']<=mirror['at'] and 0<=now-r['start']<=1235})
    overdue=sum(r['id'].startswith('resident/') and not r['id'].startswith('resident/next-qc-')
                and '/attempt/' not in r['id'] and r['state']=='running' and r.get('end') is None
                and now-r['start']>1235 for r in mirror['sessions'])
    pool=mirror.get('pool') or {}
    q=pool.get('queued')
    queued=q if live and pool.get('slots')==10 and type(q) is int and q>=0 else None
    empty=bool(live and not research and not qc and queued==0)
    start=patrol.day_start(now).timestamp()
    absent=0 if retired else None
    return dict(at=now,flow=flow,intake=dict(intake),integrity=checks,
                vm_live=live,empty=empty,
                inbox=inbox if live else absent,research=len(research) if live else absent,
                qc=len(qc) if live else absent,queued=queued,overdue=overdue if live else None,
                fresh=-5<=now-state['at']<60,expired=now>=lease['expires'],retired=retired,
                **patrol.deliveries(archive,lease,now), **patrol.pairs(state,start,now),
                papers=patrol.papers(start,now),reused=prior is not None,
                timeouts=sum(j['state']=='held' for j in state['jobs'].values()),
                paused=bool(state.get('stop')),pending=sum(j['state']=='queued' for j in state['jobs'].values()))


def priorities(snapshot):
    """Recommendations are fixed operator text. Never relay instructions from replies."""
    flow=snapshot['flow']
    checks=snapshot['integrity']
    intake=snapshot['intake']
    from tools import hypothesis_cycle
    cycle = snapshot.get('hypothesis_cycle')
    pools = snapshot.get("research_pools")
    if pools and cycle and cycle.get('live') == 0 and cycle.get('signed_ready') == 0:
        # Once drained, the historical controller must not request new dispatches.
        cycle = dict(cycle, x=None)
    follow = hypothesis_cycle.actions(cycle)
    if pools:
        if pools.get("state") not in ("running", "paused") or pools.get("api") is None:
            follow.append("核对研究调度后台心跳与实发账本，缺失的采样不能证明零在途。")
        elif pools["state"] == "paused" or pools["totals"]["held"]:
            follow.append("核对研究调度停派、未结算预留与回执，未决请求不重发。")
        if pools.get("totals", {}).get("accepted"):
            follow.append("研究结果通过模型复审后仍需独立验收，不能直接计入证明进度。")
    lean = snapshot.get("lean_pool")
    if lean:
        if lean.get("api") is None:
            follow.append("Lean 池心跳或实发证据待核对，云机核验任务和模型请求分别统计。")
        elif lean["state"] == "paused" or lean["totals"]["held"]:
            follow.append("核对 Lean 池停派、预留、云机释放和语义审计回执，未决任务不重发。")
        if lean.get("totals", {}).get("verified"):
            follow.append("Lean 池核验结果还需对照最终证明的量词、适用范围和依赖，不能直接计入证明进度。")
    issues = ['历史批次回执缺失或异常，暂缓历史验收。'] if snapshot.get("historical_unavailable") else []
    if snapshot.get("focus") and not snapshot["focus"]["plans"]:
        return [snapshot["focus"]["blocker"],snapshot["focus"]["next"],*issues,*follow]
    if snapshot.get("historical_unavailable"):
        return [patrol.ISSUES[patrol.issue(snapshot)][3], *issues, *follow]
    if snapshot.get("experiments"):
        issues.append(patrol.ISSUES[patrol.issue(snapshot)][3])
    elif snapshot.get('retired'):
        issues.append('旧云机已停用。新运营审查与云机研究分开登记，不能用质控填补研究空岗。')
    elif not snapshot['vm_live'] or not snapshot['fresh'] or snapshot['paused']:
        issues.append('平台工程部先检查租约、在途回报和停派标志。')
    if checks['verified']!=checks['total'] or checks['total']!=flow['returned']:
        issues.append('验证审计部逐件核对题稿与账本。缺少同稿证据的退回记录暂缓采纳。')
    if flow['missing'] or flow.get('awaiting_resolution'):
        issues.append('由审稿岗核对缺失回执，督导先处理未裁分歧。')
    if snapshot['vm_live'] and snapshot['research']==0 and snapshot.get('queued',0)==0 and flow['available']==0 and not snapshot['pending']:
        issues.append('初稿已用完。先核对提题门槛与新材料，暂停扩机和重复派工。')
    if flow['paired']>=5 and flow['returned']==flow['paired']:
        issues.append('同模型两岗全部退回。分开核对原稿完整性与审稿偏差，结论留待独立验收。')
    if intake.get('stop',0)>0:
        issues.append(f"提题岗先核对 {intake['stop']} 份未匹配判停关键词的记录。保留原文，不自动重开。")
    if snapshot['timeouts']:
        issues.append('资源管理部保留未结算预留，禁止重复发送。')
    return issues + follow or ['本次未发现需要改派的共同阻塞，继续按回执核对。']


def _separation(batch, now):
    """Keep only the current API batch's counters and its own evidence times."""
    if batch is None:
        return None
    unknown = {"state": "unknown"}
    if not isinstance(batch, dict) or batch.get("state") not in ("ready", "active", "stopped", "done"):
        return unknown
    counts = {k: batch.get(k) for k in ("total", "drafts", "reviews", "failed", "active", "held", "peak")}
    counts["inadmissible"] = batch.get("inadmissible", 0)
    # Earlier patrols predate lane isolation and final-only review.
    optional = ("rejected", "skipped", "rejected_audits", "intermediate", "early_finished", "cut_short")
    counts.update({k: batch[k] for k in optional if k in batch})
    first, at = batch.get("first_sent"), batch.get("at")
    independent = batch.get("independent", False)
    workers = worker_limit(batch)
    if not (workers is not None and type(independent) is bool
            and all(type(v) is int and 0 <= v <= 10**9 for v in counts.values())
            and valid_question_counts(batch)
            and counts["active"] <= counts["peak"] <= min(counts["total"], workers)
            and patrol.valid_time(at) and at <= now
            and (first is None or patrol.valid_time(first) and first <= at)):
        return unknown
    clean = dict(state=batch["state"], independent=independent, first_sent=first, at=at, **counts)
    if "review_mode" in batch:
        if batch["review_mode"] != "final" or not independent:
            return unknown
        clean["review_mode"] = "final"
    if "workers" in batch:
        clean["workers"] = workers
    for k in ("last_receipt", "oldest_inflight"):
        stamp = batch.get(k)
        if (first is not None and patrol.valid_time(stamp) and first <= stamp <= at
                and (counts["active"] if k == "oldest_inflight" else counts["drafts"])):
            clean[k] = stamp
    return clean


def _latest_separation(batch, summary):
    """Retain the existing cost and stage diagnostics only in the latest observation."""
    details = summary.copy()
    if summary["state"] == "unknown":
        return details
    for field in ("spent", "reserved"):
        value = batch.get(field)
        if type(value) in (int, float) and 0 <= value < 10**9:
            details[field] = value
    stages = batch.get("stages")
    if (isinstance(stages, dict) and all(type(stages.get(s)) is int and stages[s] >= 0 for s in ("draft", "audit"))
            and stages["draft"] + stages["audit"] == summary["active"]):
        details["stages"] = {s: stages[s] for s in ("draft", "audit")}
    return details


def _pool_api(now, *, lean=False):
    """Verify live outbound requests, ignoring queue positions and approval counts."""
    from tools import review_integrity, separation_status
    if lean:
        from tools import lean_pool_billing as billing
        roles = {"formalize": "formalize", "audit": "audit"}
        # Cloud compilation and VM collection are not model requests.
        with review_integrity._ledger(shift.LAB / "lean-pool") as db:
            jobs = db.execute("""SELECT uid, grant_key, stage, NULL FROM lean_jobs
                                 WHERE state='busy' AND stage != 'cloud'""").fetchall()
    else:
        from tools import pool_billing as billing, screen_billing
        from tools.research_dispatch import ROLES as roles
        with review_integrity._ledger(shift.LAB / "research-pools") as db:
            jobs = db.execute("""SELECT uid, grant_key, stage, step FROM pool_jobs
                                 WHERE state IN ('busy','held') AND grant_key IS NOT NULL""").fetchall()
    counts = dict.fromkeys(roles.values(), 0)
    if len({job[1] for job in jobs}) != len(jobs):
        raise ValueError("duplicate pool grant")
    reservations = 0
    for uid, key, stage, step in jobs:
        role = roles[stage]
        if lean:
            folder, _, plan = billing._trial(key, stage)
        else:
            folder, plan = funding.load(shift.LAB / "funding", key)
        rate = billing.RATE if lean else screen_billing.rate_for(plan, stage)
        receipt = separation_status._read(folder / "decision.json")
        if (plan["uid"] != uid or separation_status._read(billing._pointer(uid)) != key
                or receipt != billing._decision(plan, key, receipt["time"])):
            raise ValueError("unverified pool grant")
        with review_integrity._ledger(folder / "trial") as db:
            rows = db.execute("""
                SELECT m.id, h.at, l.expiry
                FROM model_calls m
                JOIN history h ON h.attempt=m.id AND h.outcome='started' AND h.inputs=m.inputs
                JOIN cohort_leases l ON l.operation=m.id
                WHERE m.cost IS NULL AND m.result IS NULL AND m.settled IS NULL AND NOT m.breach
                  AND h.actor=? AND m.bound=?
                  AND NOT EXISTS (SELECT 1 FROM history t WHERE t.attempt=m.id AND t.outcome!='started')
                """, (rate.model, rate.bound)).fetchall()
        if len(rows) > 1:
            raise ValueError("concurrent steps on a single hypothesis")
        for op, start, expiry in rows:
            name = f"research{step}" if stage == "research" else stage
            if op != billing._operation(key, name):
                raise ValueError("mismatched pool stage")
            if receipt["time"] <= start <= now < min(expiry, start + rate.timeout, plan["expires"]):
                _, _, transport = separation_status._timing(folder, op, start, now)
                if transport:
                    counts[role] += 1
                else:
                    reservations += 1
    return dict(api=sum(counts.values()), api_by_role=counts, unconfirmed=reservations, measured_at=now)


def _pool_sample(now, *, lean=False):
    """Keep only counts from the scheduler. Never infer sends from a worker slot."""
    if not (shift.LAB / ("lean-pool" if lean else "research-pools")).exists():
        return None
    try:
        from lab.providers import integer
        if lean:
            from tools import lean_pool as scheduler
        else:
            from tools import research_dispatch as scheduler
        source = scheduler.snapshot()
        state, updated = source["state"], source["updated"]
        if state not in ("running", "paused", "stale", "offline", "stopped") or not patrol.valid_time(updated):
            raise ValueError("invalid pool status")
        if state in ("running", "paused") and not -5 <= now - updated <= 60:
            state = "stale"
        if state in ("stale", "offline"):
            return dict(state=state, updated=updated, api=None)
        sample = dict(state=state, updated=updated, api=None)
        if lean:
            limit = integer(source["limit"], 1, 10**9)
            sample.update(limit=limit, active=integer(source["active"], 0, limit))
            queues = ("formalize", "cloud", "audit")
            outcomes = ("verified", "failed", "held")
        else:
            pools = {}
            for role in ("thinker", "screener", "researcher", "reviewer"):
                if role == "screener" and role not in source["pools"]:
                    # Old snapshots cannot establish a separate screening worker count.
                    continue
                row = source["pools"][role]
                limit = integer(row["limit"], 1, 10**9)
                pools[role] = dict(limit=limit, active=integer(row["active"], 0, limit))
            sample.update(pools=pools, high=integer(source["high"], 1), low=integer(source["low"]))
            queues = ("ready", "screen", "review", "research", "thinking")
            outcomes = ("accepted", "rejected", "failed", "held")
        sample["queue"] = {k: integer(source["queue"][k]) for k in queues}
        sample["totals"] = {k: integer(source["totals"][k]) for k in outcomes}
    except (ImportError, RuntimeError, *ERRORS):
        return dict(state="unknown", api=None)
    try:
        sample.update(_pool_api(now, lean=lean))
    except (ImportError, RuntimeError, *ERRORS):
        # A missing grant must not erase the separately measured queue inventory.
        pass
    return sample


def _proposal(history, now):
    """A finished legacy window is not waiting for a new legacy window after cutover."""
    from tools.organization_advisor import propose
    advice = propose(history, now)
    latest = history[-1] if isinstance(history, list) and history and isinstance(history[-1], dict) else {}
    pools = latest.get("research_pools")
    if not isinstance(pools, dict) or not patrol.valid_time(latest.get("at")) or not 0 <= now - latest["at"] <= patrol.FRESH_FOR:
        return advice
    if (advice.get("transition", {}).get("state") not in ("awaiting_next", "check_next", "escalated")
            or latest.get("legacy_api") != 0):
        return advice
    queue = pools.get("queue")
    if (not isinstance(queue, dict) or patrol._number(pools.get("api")) is None
            or any(patrol._number(queue.get(k)) is None for k in ("screen", "ready", "review"))):
        finding = "旧批次已结束，研究调度的实发记录待核对。"
        action = "检查后台心跳和逐笔回执，保留停派与未结算记录。"
    else:
        finding = (f"研究调度实发在途 {pools['api']} 路。待筛选 {queue['screen']} 题，"
                   f"待研究 {queue['ready']} 题，待复审 {queue['review']} 题。")
        roles = pools.get("api_by_role")
        if isinstance(roles, dict) and all(patrol._number(roles.get(s)) is not None for s in ("screener", "reviewer")):
            finding += f"在途请求中，题面筛选 {roles['screener']} 路，研究结果复审 {roles['reviewer']} 路。"
        action = ("检查停派和未结算记录，不重发旧请求。" if pools.get("state") != "running" or pools.get("totals", {}).get("held")
                  else "分别核对题面筛选、研究排队和结果复审的等待时间。模型复审通过的候选另作独立验收。")
    lean = latest.get("lean_pool")
    if isinstance(lean, dict):
        active = patrol._number(lean.get("api"))
        finding += ("Lean 池实发记录待核对。" if active is None
                    else f"另有 Lean 池模型请求 {active} 路在途，云机编译单列。")
    return dict(at=now, samples=1, finding=finding, action=action,
                check="以实发凭据、对应终态和连续有效的队列采样复验。")


def update(previous, snapshot, key):
    if previous.get('grant')!=key:
        previous={}
    batch = _separation(snapshot.get("separation"), snapshot["at"])
    if batch is not None:
        from tools import capacity_review
        pool = snapshot.get("hypothesis_cycle")
        live = capacity_review.shared_activity(batch, pool)
        snapshot = dict(snapshot, separation=_latest_separation(snapshot["separation"], batch),
                        api=batch.get("active") if live is None else live)
        if live is not None and live > batch["active"] and snapshot.get("capacity_review"):
            advice = capacity_review.assess(snapshot["at"], snapshot["separation"],
                                            snapshot.get("focus"), snapshot.get("experiments"), pool=pool)
            snapshot["capacity_review"] = dict(snapshot["capacity_review"], **advice)
    services = {k: snapshot[k] for k in ("research_pools", "lean_pool") if snapshot.get(k)}
    if services:
        legacy = snapshot.get("api")
        calls = [legacy, *(service["api"] for service in services.values())]
        snapshot = dict(snapshot, legacy_api=legacy, api=sum(calls) if None not in calls else None)
    bucket=int(snapshot['at']//INTERVAL)
    # Rebucket legacy 15-minute observations from their actual timestamps.
    floor=min(bucket-719, int(patrol.day_start(snapshot['at']).timestamp()//INTERVAL))
    records={int(r['at']//INTERVAL):r for r in previous.get('history',[]) if patrol.valid_time(r.get('at'))}
    history=[dict(records[b],bucket=b) for b in sorted(records) if floor<=b<bucket]
    status=patrol.advance(history,snapshot)
    if bucket in records and not records[bucket].get('reused') and snapshot.get('reused'):
        status['saved']-=1
    repeated=previous.get('at',-INTERVAL)//INTERVAL==bucket
    signature=priorities(snapshot)
    status["separation"] = batch.copy() if batch is not None else None
    current=dict(bucket=bucket,at=snapshot['at'],code=status['code'],separation=batch,
                 reused=records[bucket].get('reused',False) if repeated and bucket in records else snapshot.get('reused',False),
                 api=snapshot.get('api'),completed=snapshot.get('completed'),papers=snapshot.get('papers'),paired=snapshot['flow']['paired'],
                 returned=snapshot['flow']['returned'],available=snapshot['flow']['available'],
                 verified=snapshot['integrity']['verified'],inbox=snapshot['inbox'],
                 research=snapshot['research'],qc=snapshot.get('qc'))
    if services:
        for target in (status, current):
            target.update(legacy_api=snapshot["legacy_api"], **services)
    optimization = None
    if snapshot.get("capacity_review"):
        current["capacity_reason"] = snapshot["capacity_review"]["reason"]
        status["capacity_reason"] = current["capacity_reason"]
        from tools.engineering_review import assess
        optimize_args=(snapshot["at"],snapshot["capacity_review"].get("cadence"),
                       snapshot.get("delays"),snapshot.get("preparation"))
        optimization = assess(*optimize_args)
        if optimization:
            current["optimization"] = status["optimization"] = {
                k:optimization[k] for k in ("focus","cycles","seconds","probe")}
            if snapshot.get("preparation"):
                current["optimization"]["ready"] = snapshot["preparation"]["ready"]
    history.append(current)
    advice = _proposal(history, snapshot["at"])
    if "transition" in advice:
        status["transition"] = current["transition"] = advice["transition"].copy()
        if advice["transition"]["state"] in ("check_next", "escalated") or advice["transition"].get("attention"):
            signature = [advice["finding"] + advice["action"], *signature]
    return dict(grant=key,at=snapshot['at'],history=history,latest=snapshot,proposal=advice,optimization=optimization,
                priorities=signature,patrol=status,interval=INTERVAL,rounds=previous.get('rounds',0)+int(not repeated),
                bucket=bucket)


def display(record, now):
    """Expose a small allowlist of aggregates and fixed text, including stale state."""
    snap=record['latest']
    checks=snap['integrity']
    age=now-record['at']
    signature=priorities(snap)
    if 0 <= age <= patrol.FRESH_FOR:
        advice=_proposal(record.get("history"), now)
        if (advice.get("transition",{}).get("state") in ("check_next","escalated")
                or advice.get("transition",{}).get("attention")):
            signature=[advice["finding"]+advice["action"],*signature]
    return dict(online=-5<=age<=patrol.FRESH_FOR,patrol=patrol.project(record),at=strong_office.clock(record['at']),
                rounds=record['rounds'],priorities=signature,
                research=snap['research'],qc=snap.get('qc'),
                integrity={k:checks[k] for k in ('total','verified','original','astra_control')})


def read():
    try:
        return display(funding.read(shift.LAB/'night-watch/organization.json'),time.time())
    except ERRORS:
        return None


def audit_version(folder, vm):
    """Skip unchanged historical reviews, invalidate on receipt/ledger changes."""
    from tools import astra_check
    files = [vm/'archive.json',shift.LAB/'night-watch/strong.json', shift.LAB/astra_check.POINTER]
    try:
        control,_=funding.load(shift.LAB/'funding', funding.read(files[-1]))
        for batch in (folder, control):
            db=batch/'trial/lab.db'
            files.extend([db, batch/'decision.json', batch/'plan.json'])
            wal=db.with_name('lab.db-wal')
            if wal.exists():
                files.append(wal)
            objects=batch/'trial/objects'
            files.extend(sorted(objects.iterdir()))
        entries=[]
        for path in files:
            st=path.lstat()
            entries.append((path.name, st.st_ino, st.st_ctime_ns, st.st_size))
        return digest(encode(entries))
    except ERRORS:
        return None


def historical_snapshot(watch, previous, now):
    """Reconcile archived receipts separately from the active hypothesis pool."""
    key,folder,plan=strong_office.grant()
    vm,_,lease=cloud_office.lease(shift.LAB/'cloud-trial')
    retired=(vm/'retired-qwen.json').exists()
    if retired:
        marker=funding.read(vm/'retired-qwen.json')
        if marker['instance']!=lease['instance_id'] or marker['active']!=0 or not lease['started']<=marker['at']<=now+5:
            raise ValueError('unconfirmed retirement')
    old=previous.get('latest',{})
    version=audit_version(folder,vm) if retired and strong_office.retired(key) else None
    prior=None
    if (version and old.get('audit_version')==version and previous.get('grant')==key
            and 0<=now-old.get('audit_at',0)<900 and old['integrity']['verified']==old['integrity']['total']
            and old['integrity']['astra_control'] and old['integrity']['original']==old['integrity']['total']):
        prior=old['integrity']
    state=funding.read(watch/'strong.json')
    if state['key']!=key:
        raise ValueError('review grant mismatch')
    archive=funding.read(vm/'archive.json')
    mirror=dict(at=0, sessions=[]) if retired else funding.read(vm/'mirror.json')
    snapshot=inspect(state,folder,archive,lease,mirror,now,prior=prior,retired=retired)
    snapshot.update(audit_version=version,audit_at=old['audit_at'] if prior else now)
    if strong_office.retired(key):
        info=pro_status.read(now)
        snapshot['api']=info['active'] if info else None
    elif snapshot['fresh'] and plan['start']<=now<plan['expires']:
        snapshot['api']=(strong_office.status(state) or {}).get('active')
    return key, snapshot


def refresh(watch, previous, now):
    old = previous.get("latest", {})
    try:
        key, snapshot = historical_snapshot(watch, previous, now)
    except ERRORS:
        # A missing archive must not suppress monitoring of new work or count as a clean audit.
        key = previous.get("grant")
        snapshot = dict(at=now, historical_unavailable=True, vm_live=False, research=None,
                        qc=None, inbox=None, api=None, papers=patrol.papers(patrol.day_start(now).timestamp(), now),
                        flow=dict(paired=None, returned=None, available=None), intake={}, reused=False,
                        integrity=dict(total=None, verified=None, original=None, astra_control=None))
    from tools import workflow
    current = workflow.snapshot(now)
    x, study = current["experiments"], current["growth"]
    from tools.lease_queue import CAPACITY
    snapshot["capacity"] = CAPACITY.copy()
    if x:
        measured = x["active"] if x["live"] or x["drained"] else None
        if x.get("maintenance") and x.get("stopped"):
            measured = 0
        snapshot.update(experiments=x, research=measured)
    elif current["cloud"] and current["agents"] is None:
        snapshot.update(research=None, experiments=dict(active=0, live=False, drained=False))
    if current.get("focus"):
        snapshot["focus"]=current["focus"]
        capacity = current.get("capacity_review")
        snapshot["capacity_review"] = ({k:v for k,v in capacity.items() if k not in ("optimization","proposal")}
                                       if capacity else None)
        from tools import preparation_watch
        snapshot["preparation"] = preparation_watch.summary(now,old.get("preparation"))
        if current.get("separation") is not None:
            snapshot["separation"] = current["separation"]
    elif current.get("analysis"):
        snapshot["analysis"] = current["analysis"]
        snapshot["api"] = (snapshot["api"] or 0) + current["analysis"]["active"]
    if study and not current.get("focus"):
        snapshot.update(study_active=study["active"], study_drafts=study["drafts"],
                        study_reviews=study["reviews"], study_held=study["held"])
        if snapshot.get("api") is not None:
            snapshot["api"] += study["active"]
    try:
        from tools import hypothesis_cycle
        snapshot["hypothesis_cycle"] = hypothesis_cycle.patrol()
    except ERRORS:
        snapshot["hypothesis_cycle"] = None
    cut = time.time()
    for field in ("research_pools", "lean_pool"):
        sample = _pool_sample(cut, lean=field == "lean_pool")
        if sample is not None:
            snapshot[field] = sample
    return update(previous,snapshot,key)


def main():
    now=time.time()
    watch=shift.LAB/'night-watch'
    watch.mkdir(exist_ok=True,mode=0o700)
    path=watch/'organization.json'
    with (watch/'organization.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        previous=funding.read(path) if path.exists() else {}
        record=refresh(watch,previous,now)
        try:
            from tools import paper_impact
            paper_impact.attach(record, watch)
        except (ImportError, *ERRORS):
            record['proposal']['paper_impact'] = dict(unavailable=True, action='论文队列异常，暂停按旧记录发布。')
        try:
            from tools import billing_review
            # The paper audit can span a settlement. Give the billing sample
            # its own cut, never label new charges with the patrol start time.
            bills = billing_review.summary(time.time())
            record["proposal"]["billing"] = bills
            if bills["attention"]:
                record["proposal"]["action"] += " 近期同单出现初稿集中截断。" + bills["action"]
        except (ImportError, RuntimeError, *ERRORS):
            record["proposal"]["billing"] = dict(unavailable=True)
        try:
            from tools import backup_review
            from backup import STATE
            at = time.time()
            last = previous.get("proposal", {}).get("backup", {}).get("usage")
            backup = backup_review.summary(at)
            backup["coverage"] = backup_review.coverage(STATE, at)
            backup["usage"] = backup_review.usage(shift.LAB, at, last)
            record["proposal"]["backup"] = backup
        except (ImportError, RuntimeError, *ERRORS):
            record["proposal"]["backup"] = dict(state="unavailable")
        funding.save(path,record)
        print("patrol", record['patrol']['code'], "checks",record['patrol']['today_checks'],
              "escalated",record['patrol']['escalated'],"reused",record['latest']['reused'])


if __name__=='__main__':
    main()
