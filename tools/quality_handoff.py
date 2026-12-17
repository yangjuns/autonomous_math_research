"""One-shot operational handoff. Only closed, aggregated VM measurements may leave the host."""

import hashlib
import itertools
import json
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from statistics import median

from tools import office_quality as qc
from tools import quality_status as status


def timings(archive):
    sessions = {r["id"]: r for r in archive["sessions"]}
    if len(sessions) != len(archive["sessions"]):
        raise ValueError("duplicate session")

    def get(key):
        return sessions["resident/" + qc.ident(key) + "/" + qc.POSTS[positions[key] % 10]]

    sources = ["shift16-" + title for title, _ in qc.ISSUES] + [
        "inbox-" + str(i) for i in (10, 20, 30)
    ]
    positions = {source: i for i, source in enumerate(sources)}
    positions.update({"check-" + s: i + 5 for i, s in enumerate(sources)})
    original = [get(k) for k in sources]
    paired = [get("check-" + k) for k in sources]
    all_rows = original + paired
    if not all(
        r["state"] == "done"
        and r["department"] == "验证审计部"
        and 0 < r["start"] < r["end"] <= archive["at"]
        for r in all_rows
    ):
        raise ValueError("unverified input")
    if any(a["end"] > b["start"] for a, b in zip(original, paired)):
        raise ValueError("overlap with own review")
    first = original[:10]
    follow = original[10:] + paired
    delays = [c["start"] - p["end"] for p, c in zip(original, paired)]
    by_owner = [[r for r in all_rows if r["id"].endswith("/" + owner)] for owner in qc.POSTS]
    gaps = []
    for role in by_owner:
        role.sort(key=lambda r: r["start"])
        gaps.append(role[1]["start"] - role[0]["end"])
        if any(x["end"] > y["start"] for x, y in itertools.pairwise(role)):
            raise ValueError("double booked role")
    total = max(x["end"] for x in all_rows) - min(x["start"] for x in all_rows)
    seconds = lambda rows: [r["end"] - r["start"] for r in rows]
    lengths = [len(r["report"].strip()) for r in all_rows]
    attempts = [r for r in archive["sessions"] if r["id"].startswith("inbox/")]
    seen = []
    for i in sorted(archive["inbox"], key=lambda i: (i["created"], i["id"])):
        if i["kind"] != "task" or i["state"] != "analyzed":
            continue
        p, r = [sessions["inbox/" + i["id"] + "/" + s] for s in ("plan", "reply")]
        if (
            p["state"] == r["state"] == "done"
            and i["created"] <= p["start"] < r["end"] <= archive["at"]
        ):
            seen.append((p["start"] - i["created"], r["end"] - p["start"]))
    if len(seen) != 37:
        raise ValueError("wrong shift")
    tails = []
    for index in range(0, 30, 10):
        window = seen[index : index + 10]
        pos, pair = max(enumerate(window, 1), key=lambda z: sum(z[1]))
        tails.append((pos, *pair))
    if [x[0] for x in tails] != [10, 10, 1]:
        raise ValueError("source changed")
    # Isolate distinct decisions. Only static keys and finite, aggregate numbers.
    metrics = [
        (
            "staffing",
            {
                "shared_slots": 10,
                "first_jobs": 10,
                "seconds_all_ten_initially_running": min(x["end"] for x in first)
                - max(x["start"] for x in first),
                "first_vacancy_to_next_start_s": min(x["start"] for x in follow)
                - min(x["end"] for x in first),
                "median_same_seat_reuse_gap_s": median(gaps),
                "max_same_seat_reuse_gap_s": max(gaps),
                "seats_waiting_over_15s": sum(x > 15 for x in gaps),
                "scan_period_s": 5,
            },
        ),
        (
            "handoff",
            {
                "distinct_audit_pairs": len(paired),
                "reviewer_fixed_by_offset": True,
                "author_and_reviewer_same_seat": 0,
                "median_review_wait_s": median(delays),
                "max_review_wait_s": max(delays),
                "review_wait_over_60s": sum(x > 60 for x in delays),
            },
        ),
        (
            "throughput",
            {
                "closed_qc_tasks": 26,
                "first_opinions": 13,
                "followup_checks": 13,
                "shared_cpu_cores": 16,
                "max_slots": 10,
                "elapsed_s": total,
                "cumulative_slot_time_s": sum(seconds(all_rows)),
                "initial_ten_duration_p50_s": median(seconds(first)),
                "later_sixteen_duration_p50_s": median(seconds(follow)),
            },
        ),
        (
            "delivery",
            {
                "qc_outputs": 26,
                "requested_max_characters": 90,
                "nonempty": sum(v > 0 for v in lengths),
                "over_limit_count": sum(v > 90 for v in lengths),
                "output_max_chars": max(lengths),
                "median_output_chars": median(lengths),
                "limit_enforced_by_prompt_only": True,
            },
        ),
        (
            "queue",
            {
                "inbox_closed": len(seen),
                "waiting_over_300s": sum(w > 300 for w, _ in seen),
                "paired_wait_p50_s": median(w for w, _ in seen),
                "service_p50_s": median(v for _, v in seen),
                "end_to_end_p50_s": median(w + v for w, v in seen),
                "queue_dominates_count": sum(w > v for w, v in seen),
            },
        ),
        (
            "coverage",
            {
                "inbox_closed": len(seen),
                "group_size": 10,
                "batches_frozen": 3,
                "ungrouped_recent_jobs": len(seen) - 30,
                "tail_wait_over_300s": sum(w > 300 for w, _ in seen[30:]),
                "grouping_by_arrival": True,
                "only_finished_jobs_in_scope": True,
            },
        ),
        (
            "workflow",
            {
                "inbox_stage_sessions": len(attempts),
                "completed_inbox_jobs": len(seen),
                "interrupted_stages": sum(r["state"] == "interrupted" for r in attempts),
                "completed_stages": sum(r["state"] == "done" for r in attempts),
                "retired_after_running_zero": True,
                "admin_stages_required": 4,
            },
        ),
        (
            "review",
            {
                "ten_item_peak_time_checks": 3,
                "wrong_maximum_in_initial_response": 2,
                "wrong_item_index_after_same_model_review": 2,
                "reviewers_different_roles": True,
                "deterministic_replay_available": True,
                "highest_actual_time_s": max(sum(v[1:]) for v in tails),
            },
        ),
        (
            "quality",
            {
                "vm_receipts": len(sessions),
                "quality_receipts": 26,
                "succeeded_transport": 26,
                "separately_accepted_quality_reports": 0,
                "eligible_as_proof_progress": 0,
                "recorded_research_workers_during_audit": 0,
                "qc_peak": 10,
                "research_target": 10,
            },
        ),
        (
            "cost",
            {
                "vm_qc_external_requests": 0,
                "resident_tasks": 26,
                "elapsed_shared_vm_seconds": total,
                "lease_estimate_usd": 13.90,
                "lease_seconds": 86400,
                "dedicated_to_qc": False,
                "confirmed_final_vm_bill": False,
            },
        ),
    ]
    return [
        (name, {key: round(v, 2) if type(v) == float else v for key, v in values.items()})
        for name, values in metrics
    ]


def evidence():
    import cloud_office

    folder, _, job = cloud_office.lease()
    now = time.time()
    proof = status.retired(now)
    # Manual adjudication (two wrong indices) is valid only for this immutable source.
    raw = (folder / "archive.json").read_bytes()
    if (
        hashlib.sha256(raw).hexdigest()
        != "e216754456b5e1495aa09b2e22730589bb187dd368c8f708f59bee1251af6a4c"
    ):
        raise ValueError("source changed")
    archive = json.loads(raw)
    if (
        not proof
        or proof["submitted"] != 26
        or proof["failed"]
        or proof["peak"] != 10
        or proof["closed"] != archive["at"]
        or job["decision"] != "approved"
    ):
        raise ValueError("closed cohort required")
    return timings(archive)


def drain(items, submit, slots):
    """Fill released slots immediately. On a fault keep existing calls, halt new ones."""
    queue = iter(items)
    results = {}
    live = {}
    stopped = False
    with ThreadPoolExecutor(max_workers=slots) as pool:
        while True:
            while not stopped and len(live) < slots:
                item = next(queue, None)
                if item is None:
                    break
                live[pool.submit(submit, *item)] = item[0]
            if not live:
                return results
            ready, _ = wait(live, return_when=FIRST_COMPLETED)
            for job in ready:
                key = live.pop(job)
                result = job.result()
                results[key] = result
                if result["state"] != "done":
                    stopped = True


def operation(focus, metrics):
    from lab.store import digest, encode

    prompt = {"focus": focus, "metrics": metrics}
    return digest(encode(["closed-operations-20261216", prompt])), prompt


def run():
    from tools import pro_review, pro_status

    materials = evidence()
    now = time.time()
    current = pro_status.read(now)
    if (
        not current
        or current["held"]
        or current["failed"]
        or current["active"]
        or current["completed"] != 1
        or current["effort"] != "max"
        or current["model"] != "GPT-6.3 Astra"
        or pro_review._stopped()
        or len(materials) + 1 > pro_review.MAX_CALLS
        or len(materials) > pro_review.WORKERS
        or pro_review.RATE.bound * len(materials) / 1e9 + current["spent"] > current["cap"]
    ):
        raise RuntimeError("no unattended dispatch")

    def submit(focus, metrics):
        return pro_review.call(*operation(focus, metrics))

    results = drain(materials, submit, pro_review.WORKERS)
    for focus, row in results.items():
        print(focus, row["state"], row["usd"])
    print(pro_status.read(time.time()))


if __name__ == "__main__":
    run()
