"""Read-only costs of separately approved draft/review studies. No provider calls."""
import argparse
from collections import Counter
import json
import time

from lab import shift
from lab.store import digest, encode
from tools import separation_status as status

# Advisory only. One historical cluster is too little evidence to pause work.
WINDOW = 60
COUNT = 3
ADVICE = "新题先核对首个可判定步骤与判停证据。保留独立复审、推理档位、输出上限和并行席位，不重发旧题。"


def _truncated(root, row):
    """Require a priced failure and an explicit terminal stream, not token length alone."""
    status._invalid_answer(root, row)
    result = status.analysis_status._object(root, row["result"])
    op = row["id"]
    path = root.parent / "timing" / op
    status._require(path.stat().st_size <= 2048)
    trace = status._read(path)
    if trace.get("incomplete_reason") != "max_output_tokens":
        return False
    # Read the final event itself. The live monitor can legitimately project
    # a later stream back to an earlier sampling cut, which cannot prove cost.
    ms = status.integer(trace["ms"])
    sent = status.integer(trace["sent_ms"], 0, ms)
    status.integer(trace["headers_ms"], sent, ms)
    at = trace["at"]
    status._require(type(at) in (float, int) and row["start"] <= at
                    and at + ms / 1000 <= row["settled"] <= row["finished"]
                    and trace["status"] == 200
                    and trace["terminal"] == trace["state"] == "response.incomplete"
                    and trace["trace"][-1] == [ms, "response.incomplete"]
                    and result["usage"]["output_tokens"] == status.RATE.max_tokens)
    return True


def _cluster(times):
    times = sorted(times)
    return next((end for start, end in zip(times, times[COUNT-1:]) if end - start <= WINDOW), None)


def _single_step(plan, ledger, successful):
    """A one-step lane still needs a separate review and may be time-critical."""
    sizes = Counter(plan["lanes"])
    totals = dict(draft_nusd=0, audit_nusd=0, questions=0, pairs=0, paired_nusd=0)
    for question, lane in zip(plan["questions"], plan["lanes"], strict=True):
        if sizes[lane] != 1:
            continue
        totals["questions"] += 1
        paid = []
        for stage in status.STAGES:
            op = digest(encode([status.grant.GRANT, question, stage]))
            row = ledger.get(op)
            if row is not None and row["cost"] is not None:
                totals[stage + "_nusd"] += row["cost"]
                if op in successful:
                    paid.append(row["cost"])
        if len(paid) == len(status.STAGES):
            totals["pairs"] += 1
            totals["paired_nusd"] += sum(paid)
    # A same-usage price comparison only. Neither the paid amount nor the
    # approved ceiling can be reduced on the strength of this estimate.
    totals["hypothetical_batch_discount_nusd"] = totals["paired_nusd"] // 2
    return totals


def _summarize(root, plan, ledger, report):
    # Keep all costs, including failed reviews and paid drafts with no review.
    spent = reserved = output = 0
    hits = {"draft": [], "audit": []}
    successful = set()
    calls = {c["id"]: c for c in report["calls"]}
    status._require(len(ledger) == len(calls) == len(report["calls"]))
    source = str(root.relative_to(shift.LAB))
    for op, row in ledger.items():
        call = calls.pop(digest(encode([source, op]))[:10])
        if row["cost"] is None:
            reserved += row["bound"]
            continue
        spent += row["cost"]
        result = status.analysis_status._object(root, row["result"])
        status._priced(result, row)
        if call["state"] == "success":
            successful.add(op)
        output += result["usage"]["output_tokens"] * status.RATE.output_nusd
        if call["state"] == "failed" and _truncated(root, row):
            stage = "draft" if call["stage"] == status.STAGES["draft"] else "audit"
            hits[stage].append((row["finished"], row["cost"]))
    status._require(not calls and spent == round(report["spent"] * 10**9)
                    and reserved == round(report["reserved"] * 10**9) and spent + reserved <= plan["cap"])
    pairs = report["reviews"]
    capped_cost = {stage: sum(cost for _, cost in group) for stage, group in hits.items()}
    return dict(state=report["state"], questions=report["total"], calls=len(ledger),
                single_step=_single_step(plan, ledger, successful),
                spent_nusd=spent, reserved_nusd=reserved, output_nusd=output,
                failed=report["failed"], active=report["active"], held=report["held"],
                rejected=report["rejected"], skipped=report["skipped"], inadmissible=report["inadmissible"],
                draft_truncated=len(hits["draft"]), audit_truncated=len(hits["audit"]),
                draft_truncated_nusd=capped_cost["draft"], audit_truncated_nusd=capped_cost["audit"],
                truncated_nusd=sum(capped_cost.values()),
                cluster_at=_cluster(t for t, _ in hits["draft"]), pairs=pairs,
                pair_median_ms=report["latency"].get("pair", {}).get("median_ms"),
                spent_per_pair_nusd=round(spent / pairs) if pairs else None)


def review(pointer, now):
    """Revalidate the grant and ledger on both sides of request reconstruction."""
    key = status._read(pointer)
    root, plan, approval = status._approval(pointer, key, now)
    before = status._ledger(root, approval)
    report = status._report(pointer, key, now)
    item = _summarize(root, plan, before[0], report)
    status._require(before == status._ledger(root, approval)
                    and (root, plan, approval) == status._approval(pointer, key, now)
                    and key == status._read(pointer))
    return dict(grant=key[:12], grant_seconds=plan["expires"] - plan["start"], **item)


def summary(now, *, all_studies=False):
    """Bound patrol work and never replace a missing recent study with an older one."""
    rows = []
    for study in reversed(status.grant.agenda.STUDIES):
        if not status.pursuit.config(study):
            continue
        try:
            rows.append(review(shift.LAB / study.pointer, now))
        except status.analysis_status.ERRORS:
            rows.append(dict(state="unknown"))
        if not all_studies and len(rows) == 4:
            break
    missing = sum(r["state"] == "unknown" for r in rows)
    alert = any(r.get("cluster_at") is not None for r in rows)
    return dict(at=now, recent=rows, unavailable=missing,
                attention=True if alert else None if missing or not rows else False, action=ADVICE)


def _possible_cluster(pointer):
    # Negative prefilter only. A full-price output must cost at least this
    # much, even with free input. Validate every possible match via review().
    key = status._read(pointer)
    status._require(status.astra_budget.ID.fullmatch(key))
    root = shift.LAB / "funding" / key / "trial"
    minimum = status.RATE.output_nusd * status.RATE.max_tokens
    with status.review_integrity._ledger(root) as db:
        rows = db.execute("SELECT 1 FROM model_calls WHERE cost >= ? LIMIT ?",
                          (minimum, COUNT)).fetchall()
    status._require(key == status._read(pointer))
    return len(rows) == COUNT


def candidate_notice(context, now):
    """Compare only identical instructions. Keep this out of signed preflight data."""
    deadline = time.monotonic() + .25
    partial = False
    for study in reversed(status.grant.agenda.STUDIES):
        if study.context == context and status.pursuit.config(study):
            if time.monotonic() >= deadline:
                partial = True
                break
            pointer = shift.LAB / study.pointer
            try:
                if not _possible_cluster(pointer):
                    continue
                row = review(pointer, now)
            except status.analysis_status.ERRORS:
                partial = True
                continue
            if row["cluster_at"] is not None:
                return (f"同一公共说明曾出现初稿集中截断。该单共 {row['draft_truncated']} 份初稿、"
                        f"{row['audit_truncated']} 份复审触顶，登记 {row['truncated_nusd']/1e9:.6f} 美元。"
                        "题目不同，无法据此推断原因。" + ADVICE)
    return "历史费用对照不完整，详见账单巡查。" if partial else None


def main():
    parser = argparse.ArgumentParser(description="只读核对共享假设工单，金额单位为纳美元。")
    parser.add_argument("--all", action="store_true", help="检查所有登记过的共享假设工单")
    args = parser.parse_args()
    print(json.dumps(summary(time.time(), all_studies=args.all), ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
