"""Read-only capacity advice at one patrol cut. Only public counts enter the text."""
from tools.experiment_status import FRESH
from tools.separation_protocol import MAX_WORKERS, WORKERS


def _counts(*values):
    return all(type(v) is int and 0 <= v <= 10**9 for v in values)


def worker_limit(batch):
    """Only historical reports without a worker field inherit the original cap."""
    if not isinstance(batch, dict):
        return None
    workers = batch.get("workers", WORKERS)
    return workers if type(workers) is int and WORKERS <= workers <= MAX_WORKERS else None


def terminal_count(batch):
    """Early exits already count as reviews, failures or inadmissible steps."""
    return sum(batch.get(k, 0) for k in (
        "reviews", "intermediate", "failed", "inadmissible", "rejected", "skipped"))


def _valid_indices(batch):
    """Patrols retain counts only. Validate all index lists present in a full report."""
    seen = set()
    for field, count in (("concluded_indices", "early_finished"), ("intermediate_indices", "intermediate"),
                         ("skipped_indices", "skipped"), ("inadmissible_indices", "inadmissible"),
                         ("cut_short_indices", "cut_short")):
        if field not in batch:
            continue
        indices = batch[field]
        if (type(indices) is not list or len(indices) != batch.get(count, 0)
                or not all(type(i) is int and 1 <= i <= batch["total"] for i in indices)
                or len(set(indices)) != len(indices)):
            return False
        if count in ("intermediate", "early_finished", "cut_short") and batch["total"] in indices:
            return False
        if count == "skipped" and 1 in indices:
            return False
        if count == "cut_short":
            # An unsuccessful exit may already be listed as inadmissible.
            blocked = batch.get("inadmissible_indices", ())
            if "inadmissible_indices" in batch and len(set(indices).difference(blocked)) > batch["failed"]:
                return False
            seen.difference_update(blocked)
        if not seen.isdisjoint(indices):
            return False
        seen.update(indices)
    return True


def valid_question_counts(batch, *, signed_draft_limit=False):
    total, drafts, reviews, active, held, failed = (
        batch.get(k) for k in ("total", "drafts", "reviews", "active", "held", "failed"))
    inadmissible, rejected, skipped = (batch.get(k, 0) for k in ("inadmissible", "rejected", "skipped"))
    early, intermediate = batch.get("early_finished", 0), batch.get("intermediate", 0)
    cut = batch.get("cut_short", 0)
    if not (_counts(total, drafts, reviews, active, held, failed, inadmissible, rejected, skipped,
                    early, intermediate, cut)
            and total and reviews + intermediate + max(inadmissible, cut) <= drafts <= total - skipped
            and terminal_count(batch) + active + held <= total
            and early <= reviews and cut <= failed + inadmissible and early + cut <= skipped
            and (not skipped or rejected or early or cut or
                 (signed_draft_limit and failed >= 2 and batch.get("independent") is True
                  and batch.get("review_mode") == "final" and "skipped_indices" in batch))
            and (not (rejected or early or intermediate or cut) or batch.get("independent") is True)
            and intermediate < total - skipped
            and (batch.get("state") != "done" or reviews + intermediate + skipped == total)
            and _valid_indices(batch)):
        return False
    if "rejected_audits" not in batch:
        return True
    audits = batch["rejected_audits"]
    return (_counts(audits) and audits <= rejected
            and reviews + intermediate + max(inadmissible, cut) + audits <= drafts
            and drafts + rejected - audits + skipped <= total)


def isolation_note(batch):
    if not batch.get("early_finished") and not batch.get("cut_short"):
        return (f"有 {batch['rejected']} 题被拒，所在假设已隔离，后续 {batch.get('skipped', 0)} 题未发送。"
                "被拒请求保留原费用预留")
    notes = []
    if batch.get("early_finished"):
        notes.append(f"有 {batch['early_finished']} 条假设在复审后提前结束")
    if batch.get("cut_short"):
        notes.append(f"有 {batch['cut_short']} 条假设未完成复审而中止")
    if batch.get("rejected"):
        notes.append(f"有 {batch['rejected']} 题被拒，所在假设已隔离")
    notes.append(f"合计 {batch.get('skipped', 0)} 个后续步骤未发送")
    if batch.get("rejected"):
        notes.append("被拒请求保留原费用预留")
    return "。".join(notes)


def shared_activity(batch, pool):
    """Validate a separately measured pool total, which includes this order."""
    if not isinstance(batch, dict) or not isinstance(pool, dict):
        return None
    live, vacant, limit = (pool.get(k) for k in ("live", "vacant", "x"))
    active = batch.get("active")
    if (_counts(live, vacant, limit, active) and limit == worker_limit(batch)
            and live + vacant == limit and active <= live and batch.get("independent") is True):
        return live
    return None


def _api(batch, pool=None):
    if batch is None:
        return "未见本批 API 账本", None
    unknown = "API 在途及未结算数未知", (
        "api_unknown", "本批 API 账本待核对", "先查授权和收发回执，暂不增加 API 并发。")
    if not isinstance(batch, dict) or batch.get("state") not in ("ready", "active", "stopped", "done"):
        return unknown
    total, drafts, reviews, active, held, failed = (
        batch.get(k) for k in ("total", "drafts", "reviews", "active", "held", "failed"))
    inadmissible = batch.get("inadmissible", 0)
    intermediate = batch.get("intermediate", 0)
    workers = worker_limit(batch)
    peak = batch.get("peak", active)
    if not (workers is not None and type(batch.get("independent", False)) is bool
            and valid_question_counts(batch) and _counts(peak) and active <= peak <= min(total, workers)):
        return unknown
    final = batch.get("review_mode") == "final" or bool(intermediate or batch.get("early_finished"))
    planned = f"本批 API 最多 {total} 问" if final else f"本批 API 账本共 {total} 题"
    evidence = (f"{planned}，有效初稿 {drafts} 份，复审回执 {reviews} 份，"
                f"在途 {active}/{workers} 路，另有 {held} 次未结算，失败 {failed} 次")
    if intermediate:
        evidence += f"。初稿中有 {intermediate} 份为已执行的中间问，未单独送审"
    if inadmissible:
        evidence += f"，另有 {inadmissible} 份初稿未通过复审输入检查，已停止该题"
    if batch.get("rejected") or batch.get("early_finished") or batch.get("cut_short"):
        evidence += "。" + isolation_note(batch)
    pooled = shared_activity(batch, pool)
    if pooled is not None and pooled > active:
        evidence += f"。共享池合计在途 {pooled}/{workers} 路，其中其他工单 {pooled-active} 路"
    if held:
        return evidence, ("api_held", "本批有未结算的 API 请求",
                          "先核对发送记录和结算回执，避免重复发送，暂不增加 API 并发。")
    if batch.get("rejected") and terminal_count(batch) == total and not failed:
        return evidence, ("api_isolated", "本批已结束，拒绝题已隔离",
                          "只核验已收齐的稿件，保留拒绝记录，不再派发本批。")
    if batch["state"] == "stopped":
        return evidence, ("api_stopped", "本批已停止新派",
                          "只接收在途回执，核对判停依据，保留独立验收。")
    if pool is not None and pooled is None:
        return evidence, ("api_unknown", "共享池在途数待核对",
                          "等待各工单回执一致后再判断剩余席位。")
    if failed:
        return evidence, ("api_failed", "本批有失败请求",
                          "先查失败原因，保留其余题目的独立复审，不重发失败请求。")
    if reviews + intermediate + batch.get("skipped", 0) == total:
        title = "本批所需模型复审已收齐" if final else "本批模型复审已收齐"
        return evidence, ("independent_review", title,
                          "先独立核对结论、前提和证明依赖，暂不增派初稿。")
    if not drafts and not batch.get("independent"):
        return evidence, ("first_draft", "首题尚无有效初稿",
                          "先单独处理首题，收到有效初稿后再放行其余题目。")

    # An inflight call covers one unfinished step. An intermediate draft has
    # already handed off to the next step and needs no individual audit.
    pending = total - terminal_count(batch) - active
    if not pending:
        action = ("等待回执，按假设接续提问或送交末次复审，无需增加 API 并发。" if final
                  else "等待回执，初稿到件即独立复审，无需增加 API 并发。")
        return evidence, ("api_inflight", "本批剩余题目均在途", action)
    if pooled == workers and pooled > active:
        return evidence, ("api_limit", f"共享池已达 {workers} 路上限",
                          "保持在途任务，释放一席后接续一条已签假设。")
    if active == workers:
        return evidence, ("api_limit", f"API 已达本批 {workers} 路上限",
                          "有空位时优先独立复审，按原上限接续新题。")
    extra = min(workers - (pooled if pooled is not None else active), pending)
    stages = batch.get("stages")
    auditing = stages.get("audit") if isinstance(stages, dict) else None
    # If stage detail is absent, use a lower bound for unassigned audits.
    waiting = (drafts - reviews - intermediate - inadmissible
               - batch.get("rejected_audits", batch.get("rejected", 0))
               - (auditing if _counts(auditing) and auditing <= active else active))
    if waiting > 0:
        return evidence, ("audit_pending", "已有初稿尚未送审",
                          f"在授权内最多再并行 {extra} 路，优先为可继续的初稿安排独立复审。")
    return evidence, ("api_headroom", "已放行题目仍有待派项",
                      f"核对预算和服务商限额，现有授权内最多再并行 {extra} 路。")


def _vm(now, pool):
    if not isinstance(pool, dict):
        return "云机实时队列未知", None
    if pool.get("maintenance") or pool.get("stopped"):
        return "云机维护或停用批次已排除", None
    if pool.get("drained"):
        return "云机本批队列已结束", None
    at, expires = pool.get("at"), pool.get("expires")
    active, seats, queued = (pool.get(k) for k in ("active", "seats", "queued"))
    queue = pool.get("queue")
    if not (pool.get("live") is True and type(at) in (int, float) and type(expires) in (int, float)
            and 0 <= now - at <= FRESH and now < expires):
        return "云机缺少租期内的有效回报", (
            "vm_unknown", "云机负载未知", "先核对租期和进展回报，暂不增租云机。")
    if not isinstance(queue, dict):
        return "云机席位与队列缺少配套回报", None
    busy, reviewing, slots, dead = (queue.get(k) for k in ("busy", "reviewing", "review_slots", "dead"))
    direct_check = pool.get("kind") == "lookahead" and slots == reviewing == 0
    if not (_counts(active, seats, queued, busy, reviewing, slots, dead) and (slots or direct_check) and seats
            and active <= busy <= seats and queue.get("ready") == queued):
        return "云机席位与队列数据待核对", None
    evidence = (f"云机进展回报 {active}/{seats} 席，已领取 {busy} 项，待派 {queued} 项，"
                + ("每项双向计算" if direct_check else f"未结复核 {reviewing} 项，复核席 {slots} 个"))
    if dead or busy > active:
        return evidence + f"，失效 {dead} 项", (
            "vm_leases", "云机任务存在失效或进展缺报", "先核对租约和任务进展，暂不增派云机 Agent 或增租。")
    # Reviewing includes leased reviews. Only the excess must be waiting.
    if reviewing > slots:
        return evidence, ("vm_review", f"云机至少有 {reviewing - slots} 项等待复核",
                          "优先增加独立复核能力，暂不增加搜索席或增租云机。")
    if reviewing and not queued and not active:
        return evidence, ("vm_acceptance", "云机候选仍需独立复核",
                          "核对复核进展和回执，暂不增加搜索席或增租云机。")
    if queued and active == seats:
        return evidence, ("vm_pressure", "云机搜索满席且有排队",
                          "先查持续排队时长和主机负载。确认算力饱和后再评估增租云机。")
    if queued:
        return evidence, ("vm_dispatch", "云机有排队且现有席位未用满",
                          f"先查派发器，按授权最多再用 {min(queued, seats - active)} 个现有搜索席，暂不增租云机。")
    return evidence, None


def _proof(focus):
    plans = focus.get("plans") if isinstance(focus, dict) else None
    if not _counts(plans):
        return "证明方案数未知", ("focus_unknown", "证明复核记录待核对", "核对未证步骤后再评估增派 Agent。")
    if not plans:
        return "证明复核记录中完整方案 0 份", (
            "proof_gap", "P vs NP 尚无完整证明方案", "先拆分独立可证伪的命题，明确判停条件后再增派 Agent。")
    evidence = f"证明复核记录中已登记方案 {plans} 份"
    remaining = focus.get("remaining")
    if _counts(remaining):
        evidence += f"，尚未核验 {remaining} 步"
        if not remaining:
            return evidence, ("final_review", "已登记步骤均有复核记录",
                              "优先独立复查最终定理及全部依赖，暂不增派研究 Agent。")
    return evidence, ("proof_review", "需核对证明步骤和依赖", "先核对独立验收记录，按未证步骤决定是否增派 Agent。")


def assess(now, separation, focus, experiments, *, pool=None):
    """Project current evidence only. A single queue sample cannot establish VM saturation."""
    api_text, api = _api(separation, pool)
    vm_text, vm = _vm(now, experiments)
    proof_text, proof = _proof(focus)
    advice = [item for item in (api, vm) if item] or [proof]
    # An observed VM bottleneck outranks normal API traffic, but never a
    # blocked batch. Always display both actions when both sources report.
    if (api and vm and vm[0] != "vm_unknown"
            and api[0] not in ("api_unknown", "api_held", "api_stopped", "api_failed")):
        advice.reverse()
    reason, conclusion, _ = advice[0]
    action = "".join(item[2] for item in advice)
    if not vm:
        action += "暂无增租云机的依据。"
    return dict(at=now, reason=reason, conclusion=conclusion, action=action,
                evidence="。".join((api_text, vm_text, proof_text)) + "。")
