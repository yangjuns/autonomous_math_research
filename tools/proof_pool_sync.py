"""Check cloud lease, statement provenance, interval overlap, and Lean receipts."""

from collections import Counter
from pathlib import Path
import subprocess
import time
import zlib

import cloud_trial as vm
from tools import proof_pool_worker as worker, verification_sync as sync, proof_service
from tools.proof_tasks import Catalog


def require(ok):
    if not ok:
        raise ValueError("invalid pool record")


def read_message(text, run):
    for line in reversed(text.splitlines()):
        if line.startswith("PROOF_POOL_V1 "):
            try:
                obj = sync.unpack(line.split(" ", 1)[1])
                if isinstance(obj, dict) and obj.get("run") == run:
                    return obj
            except (ValueError, TypeError, zlib.error):
                continue


def queue_report(packet, tasks, done, active):
    stats = packet["queue"]
    fields = ("ready", "busy", "reviewing", "dead", "retries", "batches",
              "published", "remaining", "review_slots")
    require(all(type(stats[k]) is int and stats[k] >= 0 for k in fields))
    require(stats["producer_at"] == packet["at"] and stats["review_slots"] == proof_service.REVIEWS)
    require(stats["ready"] == packet["pending"] and len(active) <= stats["busy"] <= worker.SEATS)
    require(stats["published"] + stats["remaining"] == len(tasks))
    require(stats["batches"] <= stats["published"] and bool(stats["batches"]) == bool(stats["published"]))
    dead_search = stats["published"] - len(done) - stats["busy"] - stats["ready"]
    dead_reviews = sum(r["state"] == "candidate" for r in done) - stats["reviewing"]
    require(min(dead_reviews, dead_search) >= 0 and dead_reviews + dead_search == stats["dead"])
    require(packet["drained"] == (not any(stats[k] for k in
            ("remaining", "busy", "ready", "reviewing", "dead"))))
    return {k:stats[k] for k in (*fields, "producer_at")}


def verify(packet, plan, jobs, now):
    at = packet["at"]
    require(packet["run"] == plan["run"] and plan["start"] <= at <= min(now + 3, plan["expires"]))
    require(
        type(packet["drained"]) is bool
        and type(packet["pending"]) is int
        and packet["pending"] >= 0
    )
    if plan.get("bundle"):
        require(isinstance(jobs, Catalog) and len(jobs.base) == plan["count"])
        jobs = list(jobs.tasks(packet["ended"]).values())
    else:
        require(len(jobs) == plan["count"])
    require(plan["seats"] == worker.SEATS)
    if plan.get("expand"):
        parents = {r["id"] for r in packet["ended"] if r["state"] == "exhausted"}
        jobs = jobs + [
            child
            for t in jobs
            if t["id"] in parents and "parent" not in t
            for child in worker.local_jobs(t)
        ]
    tasks = {t["id"]: t for t in jobs}
    done, active = packet["ended"], packet["active"]
    require(isinstance(done, list) and isinstance(active, list))
    require(
        len(done) + len(active) + packet["pending"] <= len(tasks) and len(active) <= worker.SEATS
    )
    if packet["drained"]:
        require(not active and len(done) == len(tasks))
    seats = set()
    known = set()
    intervals = []
    lanes = Counter()
    totals = Counter()
    verified = []
    audits = {r["id"]:r["reviewed"] for r in done if r["state"] == "verified"}
    for row in done + active:
        key, seat, start = row["id"], row["seat"], row["start"]
        require(
            key in tasks and key not in known and type(seat) is int and 0 <= seat < worker.SEATS
        )
        known.add(key)
        require(
            plan["start"] <= start <= at and type(row["steps"]) is int and 0 <= row["steps"] <= 10
        )
        task = tasks[key]
        if "requires" in task:
            require(task["requires"] in audits and audits[task["requires"]] <= start)
        state = row["state"]
        require(row.get("run", packet["run"]) == packet["run"])
        if state not in ("failed", "interrupted"):
            require(row["steps"] >= 1)
        is_live = state == "search"
        if is_live:
            require(row in active and row["run"] == packet["run"] and seat not in seats)
            require(start <= row["progress"] <= at and row["steps"] >= 1)
            require(row["group"] == task["group"] and row["lemma"] == task["lemma"])
            seats.add(seat)
            end = at
        else:
            require(row in done and start <= row["end"] <= at)
            end = row["end"]
            require(
                state in ("interrupted", "failed", "candidate", "verified", "rejected", "exhausted")
            )
            totals[state] += 1
        if "reviewed" in row:
            require(end <= row["reviewed"] <= at)
        if row["steps"]:
            require(start < end)
            require(row["method"] in set(worker.portfolio(task)))
            intervals.append((start, 1, seat))
            intervals.append((end, -1, seat))
            lanes[seat] += 1
        if state in ("candidate", "verified", "rejected"):
            proof = worker.candidate(task, row["method"])
            require(worker.ident(proof.encode()) == row["proof"])
            if state == "verified":
                require(end <= row["reviewed"] <= at)
                verified.append(
                    dict(
                        id=key,
                        group=task["group"],
                        lemma=task["lemma"],
                        method=row["method"],
                        sha256=row["proof"],
                        reviewed=row["reviewed"],
                    )
                )
    seen = set()
    peak = 0
    for _, direction, seat in sorted(intervals):
        if direction == 1:
            require(seat not in seen)
            seen.add(seat)
            peak = max(peak, len(seen))
        else:
            require(seat in seen)
            seen.remove(seat)
    require(not seen)
    extra = dict(queue=queue_report(packet, tasks, done, active)) if plan.get("bundle") else {}
    return dict(
        **extra,
        run=plan["run"],
        at=at,
        seats=worker.SEATS,
        tasks=len(jobs),
        sources=len({r["group"] for r in jobs}),
        pending=packet["pending"],
        drained=packet["drained"],
        peak=peak,
        refilled=sum(v - 1 for v in lanes.values()),
        checked=len(verified),
        found=totals["verified"] + totals["candidate"],
        exhausted=totals["exhausted"],
        failed=totals["failed"] + totals["interrupted"] + totals["rejected"],
        active=active,
        recent=verified,
    )


def sync_once():
    key = vm.read(sync.POINTER)
    folder, plan = vm._load(vm.ROOT, key)
    job = vm.read(folder / "job.json")
    pool = vm.read(folder / "proof-pool.json")
    if job["state"] != "running" or time.time() >= job["expires"]:
        return True
    require(
        job["key"] == key
        and plan.get("verification")
        and job["decision"] == "approved"
        and pool["instance"] == job["instance_id"]
        and job["started"] <= pool["start"] < job["expires"] == pool["expires"]
    )
    require(pool["source"] == worker.ident(Path(worker.__file__).read_bytes()))
    require(vm._instance(plan, "describe", "--format=value(id)", timeout=12) == job["instance_id"])
    text = vm._instance(plan, "get-serial-port-output", "--port=1", "--start=-230000", timeout=15)
    packet = read_message(text, pool["run"])
    if not packet:
        return False
    tasks = worker.discover((Path(__file__).resolve().parents[1] / "milestones").resolve())
    if pool.get("bundle"):
        require(pool["bundle"] == proof_service.source_hash(Path(worker.__file__).parent))
        first = vm.read(folder / "whole-statements" / "proof-receipts.json")
        second = vm.read(folder / "subgoals" / "proof-receipts.json")
        require(first["run"] == pool["whole_run"] and first["drained"]
                and second["run"] == pool["parent_run"] and second["drained"])
        tasks = Catalog(tasks, first["ended"], second["ended"])
    elif pool.get("parent_run"):
        first = vm.read(folder / "whole-statements" / "proof-receipts.json")
        require(first["run"] == pool["parent_run"] and first["drained"])
        tasks = worker.next_jobs(tasks, first["ended"])
    snapshot = verify(packet, pool, tasks, time.time())
    with vm._lock(folder):
        output = folder / "proof-live.json"
        if not output.exists() or vm.read(output)["at"] < snapshot["at"]:
            vm.save(folder / "proof-receipts.json", packet)
            vm.save(output, snapshot)
            print(
                "live",
                len(snapshot["active"]),
                "peak",
                snapshot["peak"],
                "new work",
                snapshot["refilled"],
                "verified",
                snapshot["checked"],
                "failures",
                snapshot["failed"],
                flush=True,
            )
    return snapshot["drained"]


if __name__ == "__main__":
    while True:
        try:
            if sync_once():
                break
        except (
            OSError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            subprocess.SubprocessError,
        ) as exc:
            print("not synchronized", type(exc).__name__, flush=True)
        time.sleep(4)
