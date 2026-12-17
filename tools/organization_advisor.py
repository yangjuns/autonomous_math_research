"""Measure work within a grant and the open interval after its last receipt."""
from tools import institute_patrol as patrol
from tools.capacity_review import isolation_note, terminal_count
from tools.separation_protocol import WORKERS

_OUTCOMES = ("rejected", "skipped", "intermediate", "early_finished", "cut_short")


def _bucket(row):
    if not isinstance(row, dict) or not patrol.valid_time(row.get("at")):
        return None
    bucket = int(row["at"] // patrol.INTERVAL)
    supplied = row.get("bucket", bucket)
    return bucket if type(supplied) is int and supplied == bucket else None


def _series(history, *, unsent=False):
    """Newest first. Reusing an old integrity audit does not reuse a patrol."""
    from tools.institute_review import _separation

    rows = []
    previous = None
    for row in reversed(history):
        bucket = _bucket(row)
        if bucket is None:
            break
        if previous is not None:
            if row["at"] > previous["at"]:
                break
            if bucket == _bucket(previous):
                continue
            if bucket + 1 != _bucket(previous) or previous["at"] - row["at"] > patrol.FRESH_FOR:
                break
        batch = _separation(row.get("separation"), row["at"])
        if not batch or batch.get("state") == "unknown":
            break
        # Normalize only the sanitized copy, leaving historical records intact.
        batch.setdefault("workers", WORKERS)
        for key in _OUTCOMES:
            batch.setdefault(key, 0)
        if unsent:
            if (batch["state"] != "ready" or batch["first_sent"] is not None
                    or any(batch[k] for k in ("peak", "drafts", "failed", "held", "rejected", "skipped"))
                    or rows and rows[0][0]["at"] != batch["at"]):
                break
        elif batch["first_sent"] is None:
            break
        complete = batch["reviews"] + batch["intermediate"] + batch["skipped"] == batch["total"]
        if ((batch["state"] == "done") != complete
                or (batch["state"] == "active" and not batch["active"])
                or (batch["state"] == "ready" and batch["active"])):
            break
        if rows:
            newer = rows[-1][0]
            if (batch.get("review_mode") != newer.get("review_mode")
                    or any(batch[k] != newer[k] for k in ("first_sent", "total", "independent", "workers"))
                    or any(batch[k] > newer[k] for k in ("at", "drafts", "reviews", "failed",
                                                        "inadmissible", *_OUTCOMES))
                    or batch.get("rejected_audits", 0) > newer.get("rejected_audits", 0)):
                break
        rows.append((batch, row))
        previous = row
    return rows


def _unsent(batch):
    # History has no stage split. Every active request could already be an
    # audit. Only the excess is provably waiting for a first review.
    return max(0, batch["drafts"] - batch["reviews"] - batch.get("intermediate", 0) - batch["inadmissible"]
               - batch.get("rejected_audits", batch.get("rejected", 0))
               - batch["failed"] - batch["held"] - batch["active"])


def _advice(rows):
    batch, current = rows[0]
    total, drafts, reviews, active = (batch[k] for k in ("total", "drafts", "reviews", "active"))
    final = batch.get("review_mode") == "final"
    if batch["held"]:
        return (f"API 在途 {active} 路，另有 {batch['held']} 次未结算。",
                "核对原请求的发送凭据和预留，不重复发送。", "逐笔取得结算或异常处置回执。")
    if final and _closed(batch):
        if batch["state"] == "done":
            return (f"本批 {total} 问均已结束，所需独立复审已收齐 {reviews} 份。",
                    "按假设核对整条推导和末问复审。", "每条假设都有独立验收或退回依据。")
        return (f"本批 {total} 问均已结束，复审回执 {reviews} 份，失败 {batch['failed']} 问，"
                f"复审输入不合格 {batch['inadmissible']} 问。",
                "只验收已收齐的稿件，隔离异常假设，不重发。", "逐项核对终态、未发步骤和结算凭据。")
    if batch.get("rejected") and _closed(batch):
        return (f"本批 {total} 题均已结束，复审收齐 {reviews} 题，失败 {batch['failed']} 题，"
                f"复审输入不合格 {batch['inadmissible']} 题。",
                "独立验收已收齐的稿件，不重发拒绝题及其后续步骤。",
                "核对各题的终态和未发送记录，保留原预留。")
    if batch["state"] == "stopped":
        return (f"本批 API 已停止新派，仍有 {active} 路在途。",
                "保留原有复核，查明停派原因，不重开旧批次。", "核对停派记录和在途请求的终态。")
    if batch["state"] == "done":
        return (f"本批 API 复审回执已收齐 {reviews}/{total} 份。",
                "逐题独立核对前提和结论，按未证步骤决定后续分工。", "每题都有独立验收或退回依据。")
    if batch["failed"] or batch["inadmissible"]:
        return (f"API 失败 {batch['failed']} 次，另有 {batch['inadmissible']} 题未通过复审输入检查。",
                "隔离异常题，核对其余题的独立复审，不重发。", "异常逐题有判停依据，其余题有对应复审回执。")

    # Distinct buckets can straddle a boundary by only seconds.
    prior = next((older for older, row in rows[1:] if current["at"] - row["at"] >= 60), None)
    delta = ""
    if prior:
        delta = f"同批新增初稿 {drafts - prior['drafts']} 份、复审回执 {reviews - prior['reviews']} 份。"
    if not drafts and not batch["independent"]:
        return ("首题尚无有效初稿，其他题未放行。", "检查首题传输和截止时间，保留原请求。",
                "取得首份有效初稿，或核实该题判停回执。")

    waiting = _unsent(batch)
    if waiting:
        slow = prior and _unsent(prior) and prior["reviews"] == reviews
        detail = "连续采样未见新增复审回执。" if slow else delta
        return (f"{detail}至少 {waiting} 份初稿尚未送审。",
                "先查复审交接，原有席位优先用于独立复审。", "同批新增复审回执，核对未送审数是否下降。")
    free = min(batch["workers"] - active, total - terminal_count(batch) - active)
    if free:
        if not active and batch == prior:
            return ("同批连续采样无在途请求，也无新增记录。",
                    "先查派发器、授权和服务商限额，暂不扩容。", "核对同批新的发送凭据或明确的判停记录。")
        if final:
            return (f"{delta}API 在途 {active} 路，另有 {total - terminal_count(batch) - active} 问未结束。",
                    "核对同一假设的前问回执和独立假设的派发顺序。", "查看新增发送凭据及末问复审回执。")
        return (f"{delta}本批待派项最多可用 {free} 个 API 空位。",
                "核对派发顺序和剩余额度，优先使用已授权席位。", "查看同批新增发送记录及独立复审回执。")
    if batch == prior:
        return (f"连续采样未见新记录，API 仍有 {active} 路在途。",
                "核对传输进展和期限，保留原请求，不重复发送。", "查看同批新传输记录、回执或超时终态。")
    action = "跟踪原请求，假设结束时提交独立复审。" if final else "跟踪原请求，初稿到件即交独立复审。"
    return (f"{delta}API 在途 {active} 路。", action, "查看同批新增初稿、复审回执或判停依据。")


def _closed(batch):
    return (batch["state"] in ("done", "stopped") and not batch["active"] and not batch["held"]
            and terminal_count(batch) == batch["total"])


def _transition(rows):
    """Never use a poll time as a dispatch time or infer why a gap exists."""
    if not rows:
        return None
    batch, latest = rows[0]
    if _closed(batch) or (not batch["active"] and not batch["held"] and
                         (batch["state"] == "stopped" or batch["first_sent"] is None)):
        elapsed = latest["at"] - batch["at"]
        continuous = 0
        previous_at = None
        for earlier, item in rows:
            if (earlier != batch
                    or item["at"] - batch["at"] < patrol.INTERVAL):
                break
            if previous_at is not None and previous_at - item["at"] < 60:
                continue
            continuous += 1
            previous_at = item["at"]
        if not _closed(batch):
            state = "awaiting_send" if batch["first_sent"] is None else "partial_stop"
            result = dict(state=state, seconds=int(elapsed), samples=continuous)
            if continuous:
                result["attention"] = True
            return result
        return dict(state="escalated" if continuous >= 2 else "check_next" if continuous else "awaiting_next",
                    seconds=int(elapsed), samples=continuous)
    if batch["active"]:
        oldest = batch.get("oldest_inflight")
        if oldest is not None:
            age = latest["at"] - oldest
            last = batch.get("last_receipt")
            silence = latest["at"] - last if last is not None else None
            if age >= patrol.INTERVAL and (silence is None or silence >= patrol.INTERVAL):
                return dict(state="inflight_watch", seconds=int(age), samples=1, attention=True,
                            since_receipt=int(silence) if silence is not None else None)
        if batch["reviews"]:
            return dict(state="parallel_prepare", seconds=None, samples=0)


def propose(history, now):
    """Never fill a gap from another batch, a stale cut or unrelated API counters."""
    latest = history[-1] if isinstance(history, list) and history else None
    if not patrol.valid_time(now):
        now = None
    if (_bucket(latest) is None or now is None or not 0 <= now - latest["at"] <= patrol.FRESH_FOR):
        return dict(at=now, samples=0, finding="缺少有效巡查，API 在途数和云机研究人数均未知。",
                    action="先核对巡查时间和数据来源，暂不扩容。", check="取得新的有效巡查记录。")

    rows = _series(history)
    if rows:
        finding, action, check = _advice(rows)
        batch = rows[0][0]
        if batch["intermediate"]:
            finding += f"已完成 {batch['intermediate']} 个中间问，未单独送审。"
        if batch["rejected"] or batch["early_finished"] or batch["cut_short"]:
            finding += isolation_note(batch) + "。"
    else:
        finding = "缺少可核对的首发记录，API 趋势未知。"
        action = "先核对本批账本和发送凭据，暂不增加 API 并发。"
        check = "取得同批连续两次有效巡查记录。"
    research = latest.get("research")
    if type(research) is not int or not 0 <= research <= 10**9:
        finding += "云机研究人数未知。"
        check += "核对租期内的任务进展回报。"
    else:
        finding += f"云机研究 {research} 人。"
    result = dict(at=now, samples=len(rows), finding=finding, action=action, check=check)
    transition = _transition(rows or _series(history, unsent=True))
    if transition:
        result["transition"] = transition
        state = transition["state"]
        if state == "inflight_watch":
            result["finding"] += f"最早确认发送的在途请求已有 {transition['seconds']} 秒。"
            if transition["since_receipt"] is not None:
                result["finding"] += f"距最近有效收件 {transition['since_receipt']} 秒。"
            result["action"] += "检查期限与剩余输出空间，同时核对已回题和离线备题，不重发。"
            result["check"] += "仅以有效稿件或最终处置记录解除原请求跟踪，心跳不算收件。"
        elif state == "partial_stop":
            result["finding"] += f"停派批次最后记录距今 {transition['seconds']} 秒，题目未全部结清。"
            result["action"] += "核对未派题和停派依据，不视作完成或重新启动。"
            result["check"] += "核对逐题结算或明确的未派处置。"
        elif state == "awaiting_send":
            result["finding"] += f"新批已批 {transition['seconds']} 秒，尚未确认首发。"
            result["action"] += "核对批准时间、发送凭据与额度，不以获批解除等待。"
            result["check"] += "核对新批实际首发。"
        elif state == "parallel_prepare":
            result["action"] += "已回题逐项验收，备题岗同步离线预检下一题，发布准备单独进行。"
            result["check"] += "核对候选题依据、重复和判停条件，保留当前签批。"
        else:
            result["finding"] += f"截至巡查，末次回执后 {transition['seconds']} 秒未见下一批首发。"
            if state in ("check_next", "escalated"):
                if state == "escalated":
                    result["finding"] += f"连续 {transition['samples']} 次达到一个巡查周期，已升级。"
                result["action"] += "主 Agent 分查选题、独立验收、审批和发送。发布无需阻塞新题。"
            else:
                result["action"] += "核对下一批备题进度。"
            result["check"] += "以新批实际首发回执结算间隔。无合格题时保留判停依据，不为缩短间隔派单。"
        if state in ("awaiting_send","partial_stop") and transition["samples"] >= 2:
            result["finding"] += f"连续 {transition['samples']} 次未解除，已升级。"
    return result
