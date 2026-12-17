"""Follow actual service incidents during one approved Astra operations shift only."""

import argparse
import fcntl
import math
import os
import time
from statistics import median

import funding
from lab import shift
from lab.store import digest, encode
from tools import pro_review, pro_status, quality_handoff, review_integrity

STATE = "quality-follow.json"
LOCK = "quality-follow.lock"


def interval_summary(intervals):
    if len(intervals) != 10 or not all(
        math.isfinite(a) and math.isfinite(b) and 0 < a < b for a, b in intervals
    ):
        raise ValueError("ten finished calls required")
    times = [b - a for a, b in intervals]
    begin, finish = zip(*intervals)
    return {
        "distinct_operations": len(intervals),
        "start_spread_s": round(max(begin) - min(begin), 3),
        "all_active_overlap_s": round(max(0, min(finish) - max(begin)), 3),
        "fastest_s": round(min(times), 3),
        "slowest_s": round(max(times), 3),
        "median_s": round(median(times), 3),
        "sum_of_per_item_wait_for_last_s": round(sum(max(finish) - end for end in finish), 3),
    }


def verify(key, root, now):
    """Requests and receipts must match the exact source data. No raw text downstream."""
    intervals = []
    with review_integrity._ledger(root) as db:
        db.execute("BEGIN")
        for item in quality_handoff.evidence():
            op, prompt = quality_handoff.operation(*item)
            expected = digest(
                encode({"request_sha256": digest(pro_review._body(prompt)), "grant": key})
            )
            result = review_integrity._answer(db, root, op, {expected}, pro_review.RATE.model)
            if (
                not isinstance(result, dict)
                or set(result) != {"finding", "action", "verify"}
                or any(
                    not isinstance(s, str) or not s.strip() or len(s) > 160 for s in result.values()
                )
            ):
                raise ValueError("incomplete response")
            start, end = db.execute(
                """SELECT
                (SELECT min(at) FROM history WHERE attempt=m.id AND actor=? AND outcome='started'),
                settled FROM model_calls m WHERE id=?""",
                (pro_review.RATE.model, op),
            ).fetchone()
            if end > now:
                raise ValueError("future settlement")
            intervals.append((start, end))
    return interval_summary(intervals)


def candidates(summary, snapshots):
    """Closed evidence only. Never feed a model's answer back into the queue."""
    if summary["all_active_overlap_s"] > 0 and summary["slowest_s"] >= 2 * summary["fastest_s"]:
        yield (
            "api-latency",
            (
                "throughput",
                dict(
                    summary, independent_operations=True, clock_includes_queue_and_settlement=True
                ),
            ),
        )
    # Two consecutive samples are needed for a sustained backup incident.
    if len(snapshots) == 2:
        old, new = snapshots
        if 55 <= new["at"] - old["at"] <= 150 and all(s["lag"] >= 600 for s in snapshots):
            yield (
                "backup-delay",
                (
                    "coverage",
                    {
                        "remote_backup_age_s": new["lag"],
                        "prior_age_s": old["lag"],
                        "check_gap_s": new["at"] - old["at"],
                        "remote_backup_delay_threshold_s": 600,
                        "latest_local_age_s": new["local"],
                        "verified_restores_only": True,
                    },
                ),
            )


def sample(now):
    from tools.architecture_status import _backup

    r, l = _backup(now, True), _backup(now, False)
    if r["age"] is None or l["age"] is None:
        return []
    return [{"at": int(now), "lag": r["age"], "local": l["age"]}]


def plan(summary, history, seen):
    return [(event, item) for event, item in candidates(summary, history) if event not in seen]


def tick(data, key, grant, folder, now):
    if (
        pro_review._stopped()
        or funding.read(shift.LAB / pro_review.POINTER) != key
        or not grant["start"] <= now < grant["expires"] - pro_review.RATE.timeout
        or data["key"] != key
        or data.get("halted")
    ):
        return False
    batch = pro_status.read(now)
    if (
        not batch
        or batch["held"]
        or batch["failed"]
        or batch["completed"] >= pro_review.MAX_CALLS
        or batch["model"] != "GPT-6.3 Astra"
        or batch["effort"] != "max"
    ):
        return False
    current = sample(now)
    history = (data["history"] + current)[-2:] if current else []
    data.update(history=history, at=now)
    agenda = plan(data["verified"], history, data["events"])
    free = min(
        pro_review.WORKERS - batch["active"],
        pro_review.MAX_CALLS - batch["active"] - batch["completed"],
    )
    jobs = agenda[: max(free, 0)]
    # Acknowledged events survive process replacement. No implicit retries after a crash.
    for event, item in jobs:
        op, _ = quality_handoff.operation(*item)
        data["events"][event] = {"id": op, "at": now, "state": "reserved"}
    funding.save(folder / STATE, data)
    if jobs:

        def submit(event, item):
            if pro_review._stopped() or funding.read(shift.LAB / pro_review.POINTER) != key:
                return {"state": "blocked"}
            return pro_review.call(*quality_handoff.operation(*item))

        results = quality_handoff.drain(jobs, submit, len(jobs))
        for event, response in results.items():
            data["events"][event].update(state=response["state"], end=time.time())
        data["halted"] = len(results) != len(jobs) or any(
            r["state"] != "done" for r in results.values()
        )
        funding.save(folder / STATE, data)
    return not data.get("halted") and len(data["events"]) < 2


def run(key):
    os.umask(0o077)
    if key != funding.read(shift.LAB / pro_review.POINTER):
        raise ValueError("unexpected grant")
    folder, grant = funding.load(shift.LAB / "funding", key)
    root = folder / "trial"
    with (folder / LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        evidence = verify(key, root, time.time())
        data = (
            funding.read(folder / STATE)
            if (folder / STATE).exists()
            else {"key": key, "verified": evidence, "history": [], "events": {}}
        )
        if data.get("verified") != evidence or any(
            e["state"] != "done" for e in data["events"].values()
        ):
            raise ValueError("changed evidence or unsettled event")
        while tick(data, key, grant, folder, time.time()):
            time.sleep(60)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("grant")
    run(parser.parse_args().grant)
