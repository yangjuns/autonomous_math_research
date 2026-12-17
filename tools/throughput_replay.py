"""Offline replay of the same signed draft/audit chains under two schedules.

Run with python3 -B -m tools.throughput_replay. No provider or scheduler calls.
"""
from dataclasses import dataclass
import heapq
import json
import time

from lab import shift
from lab.store import digest, encode
from tools import separation_agenda as agenda, separation_status as status
from tools.separation_protocol import WORKERS
from tools.study_cadence import _time


@dataclass(frozen=True)
class Chain:
    # One worker follows a question through the measured handoff. Only
    # confirmed API requests, not the handoff, consume API occupancy.
    elapsed: float
    busy: float
    failed_busy: float
    calls: int
    outcome: str


def _chains(study, key, report, now):
    """Recover signed question order, never pair by the order of replies."""
    calls = {call["id"]: call for call in report["calls"]}
    status._require(len(calls) == len(report["calls"]) and report["total"] == len(study.questions))
    source = f"funding/{key}/trial"
    result = []
    for question in study.questions:
        parts = []
        for stage, title in status.STAGES.items():
            op = digest(encode([status.grant.GRANT, question, stage]))
            tag = digest(encode([source, op]))[:10]
            if stage == "audit" and tag not in calls:
                break
            call = calls.pop(tag)
            a, b = call["start"], call["end"]
            status._require(call["stage"] == title and call.get("confirmed_span") is True
                            and call["state"] in ("success", "failed")
                            and _time(a) and _time(b) and a < b <= now
                            and (not parts or parts[-1]["end"] <= a))
            parts.append(call)
            if call["state"] == "failed":
                break
        last = parts[-1]
        failed = last["state"] == "failed"
        outcome = "failed" if failed else "pair" if len(parts) == 2 else "inadmissible"
        result.append(Chain(last["end"] - parts[0]["start"],
                            sum(c["end"] - c["start"] for c in parts),
                            last["end"] - last["start"] if failed else 0, len(parts), outcome))
    status._require(not calls and result
                    and sum(c.outcome == "pair" for c in result) == report["reviews"]
                    and sum(c.outcome == "failed" for c in result) == report["failed"]
                    and sum(c.outcome == "inadmissible" for c in result) == report["inadmissible"]
                    and sum(c.calls for c in result) == report["drafts"] + report["reviews"] + report["failed"])
    return result


def _wall(chains):
    # FIFO in signed order. Do not exploit knowledge of future durations.
    slots = [0.0] * WORKERS
    for chain in chains:
        heapq.heapreplace(slots, slots[0] + chain.elapsed)
    return max(slots)


def _compare(batches):
    tasks = [c for batch in batches for c in batch]
    busy = sum(c.busy for c in tasks)
    grouped = sum(_wall(batch) for batch in batches)
    refill = _wall(tasks)

    def scenario(seconds):
        if not seconds:
            return None
        return dict(elapsed_s=round(seconds, 3), utilization_pct=round(100 * busy / (WORKERS * seconds), 2))

    # A FIFO example is not necessarily optimal. Even with full advance
    # knowledge, the longest chain and total work bound the possible saving.
    lower = max(max((c.elapsed for c in tasks), default=0), sum(c.elapsed for c in tasks) / WORKERS)
    return dict(slots=WORKERS, batches=len(batches), batch_sizes=[len(batch) for batch in batches],
                questions=len(tasks), pairs=sum(c.outcome == "pair" for c in tasks),
                calls=sum(c.calls for c in tasks), failed=sum(c.outcome == "failed" for c in tasks),
                inadmissible=sum(c.outcome == "inadmissible" for c in tasks),
                busy_s=round(busy, 3), failed_busy_s=round(sum(c.failed_busy for c in tasks), 3),
                handoff_s=round(sum(c.elapsed - c.busy for c in tasks), 3),
                grouped=scenario(grouped), refill=scenario(refill),
                saved_s=round(grouped - refill, 3) if tasks else None,
                saving_upper_bound_s=round(grouped - lower, 3) if tasks else None)


def summary(now):
    """Replay at most four settled studies. Reject an entire batch on missing evidence."""
    if not _time(now):
        raise ValueError("invalid observation time")
    batches = []
    incomplete = unverified = 0
    for study in reversed(agenda.STUDIES):
        pointer = shift.LAB / study.pointer
        try:
            key = status._read(pointer)
            report = status._report(pointer, key, now, cadence=True)
            status._require(status._read(pointer) == key)
            if (report["state"] not in ("done", "stopped") or report["active"] or report["held"]
                    or report["reviews"] + report["failed"] + report["inadmissible"] != report["total"]):
                incomplete += 1
                continue
            batches.append(_chains(study, key, report, now))
            if len(batches) == 4:
                break
        except status.analysis_status.ERRORS:
            unverified += 1
    batches.reverse()
    return dict(at=now, skipped_open=incomplete, skipped_unverified=unverified,
                basis="按签批顺序重放，逐批收齐或跨批持续补位。两者均不计历史批前间隔。"
                      "同题保留稿审顺序及交接时间。占用率只计确证发送至终态的时长，含失败请求。"
                      "稿审收齐不代表通过验收。",
                assumption="补位假设所有题提前就绪，忽略跨题依赖，沿用实测时长。仅作乐观上限参考，未实测提速。",
                **_compare(batches))


if __name__ == "__main__":
    print(json.dumps(summary(time.time()), ensure_ascii=False, allow_nan=False))
