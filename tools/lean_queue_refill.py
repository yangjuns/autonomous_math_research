"""Refill the Lean verifier from explicitly approved dependency closures.

python3 -B -m tools.lean_queue_refill              # local evidence only
python3 -B -m tools.lean_queue_refill refill       # at most one signed order

After the resident handoff, the local service serializes all claims and
receipt collection through lean_demand. Idle checks never contact the VM.
"""
import argparse
import json
import subprocess
import time

from lab import mission
from lab.store import digest, encode
from tools import lean_queue_deploy as queue
from tools import lean_queue_sources as sources
from tools.clock_agent_deploy import _read, require


# Only the lead reviewer may add a revision and its independently checked
# manifest digest. A catalog edit alone cannot authorize a new theorem.
APPROVED = {
    "39968997d3fea2b102e0133bbd8dbfbe86bd6f5fdc1c954a334c0ef9d80f5f9d":
        "b829fc3976395092069d7fd885b99485b37c286ac6f9fb78010fa365071be026",
    "2a41e37f0c01d3ccb0a0edd8dbc349069249def0ffc77b5763c487652ee74877":
        "69469d7376a07814fa4cfa0e246a04a41004b1cb51ecae8e9aa979de6becd8d7",
    "639ef082b4cf79b0bf19e829be0d9c5067680c5e40c1d6b03697d8ce26d3370a":
        "093813dc82c61f0f90e92fe6b82497410dd2b6e5dad1ad86efae1729eddf2854",
    "b80c5555b4f6b0757fda9a55760732e6bd68f8f5c34b83d0051f07d6d0c10115":
        "99e84e6adc176d63610a826909a49027dc41fb0cde1f7d9704414d9b74fdf4b9",
    "70716a7e6295f539dca85176122d91367c9a3f86d377a1c3f01b04b7d50659c4":
        "3698e33fe6fd5f3cf557cb419561959a4e5a2e3c5f0c501906e72f15de81f101",
    "8b009bb982f54efc8dcfe984fe066f1a6f538deffc02b2b5cd4d4a35ef73f911":
        "6c92dca0360a9ba7da2b516223d359b0b07e3d9876da1a9d518c07881d3e5219",
}
FIRST_RUN = "c1af98fb24422a63a55ffbc3e36052e8f3363f48c2cea6971050cc968d287981"


def _catalog(excluded):
    groups = {revision: [] for revision in APPROVED}
    seen = set()
    for task in sources.catalog():
        if task["source"] not in groups:
            continue
        keys = queue._signatures(task)
        require(not keys & seen and task["fragment"] not in excluded)
        seen.update(keys)
        groups[task["source"]].append(task)
    for revision, tasks in groups.items():
        ids = sorted(sources.task_id(task) for task in tasks)
        manifest = dict(metadata=sources.metadata(revision), tasks=ids)
        require(ids and digest(encode(manifest)) == APPROVED[revision])
    return groups


def _remaining(dest, record, groups, status, now):
    reports = queue._reports(dest, record, now)
    require(FIRST_RUN in reports and reports[FIRST_RUN][0]["previous"] is None)
    require(reports.keys() == {path.name for path in (dest / "jobs").iterdir()})
    used = set()
    for run, (plan, data) in reports.items():
        sent = _read(dest / "jobs" / run / "sent.json")
        require(sent["run"] == run and sent["order"] == data["order"]
                and plan["start"] <= sent["at"] <= data["accepted"])
        for task in plan["tasks"]:
            ident = sources.task_id(task)
            require(task in groups[task["source"]] and ident not in used)
            used.add(ident)
    require(len(used) == status["total"])
    return {revision: [t for t in tasks if sources.task_id(t) not in used]
            for revision, tasks in groups.items()}


def _select(report):
    now = time.time()
    status = queue.read(queue.vm.ROOT, now)
    report.update({k: status[k] for k in ("at", "fresh", "expires", "completed", "failed")})
    if status["state"] in ("unavailable", "awaiting"):
        report["reason"] = status["state"]
        return []
    context = queue.old._lease()
    folder = context[0]
    record = queue._installation(folder, now)
    groups = _catalog(record["excluded"])
    remaining = _remaining(folder / "lean-queue", record, groups, status, now)
    report.update(sources=len(groups), approved=sum(map(len, groups.values())),
                  sent=status["total"], remaining=sum(map(len, remaining.values())))
    if status["failed"] != 0:
        report["reason"] = "failed"
        return []
    if now >= record["expires"]:
        report["reason"] = "expired"
        return []
    if status["state"] not in ("done", "active"):
        report["reason"] = status["state"]
        return []
    if status["fresh"]:
        report["available"] = max(0, queue.SEATS - status["active"] - status["queued"])
    if not report["remaining"]:
        report.update(state="empty", reason="no_new_tasks")
        return []
    if not status["fresh"]:
        report["reason"] = "stale"
        return []

    # dispatch selects whole revisions. Account for already queued work and
    # never pass an empty selection, which would mean the entire catalog.
    selected = []
    for revision, tasks in remaining.items():
        if tasks and report["planned"] + len(tasks) <= report["available"]:
            selected.append(revision)
            report["planned"] += len(tasks)
    if not selected:
        report["reason"] = "capacity"
        return []
    queue.old._guard(*context)
    proof = _read(mission.PROOF)
    for revision in selected:
        item = sources.metadata(revision)
        item["proof_scope"]["reviewed_at"] = proof["reviews"][-1]["at"]
        require(mission.related(item, proof))
        queue._approved(remaining[revision])
    require(queue.read(queue.vm.ROOT, time.time()) == status)
    report.update(state="ready", reason="approved")
    return selected


def _decision():
    report = dict(state="blocked", reason="invalid_evidence", sources=None, approved=None,
                  sent=None, completed=None, failed=None, remaining=None, available=None,
                  planned=0, dispatched=0, fresh=False, at=None, expires=None)
    try:
        selected = _select(report)
    except queue.old.ERRORS:
        report.update(planned=0, available=None)
        selected = []
    return report, selected


def backlog():
    """Read local authorization, ACKs and receipts without contacting the VM."""
    from tools import lean_handoff
    if lean_handoff.switched():
        from tools import lean_demand
        return lean_demand.run()
    return _decision()[0]


def refill():
    """Report the pre-dispatch counts and any newly submitted tasks separately."""
    from tools import lean_handoff
    if lean_handoff.switched():
        from tools import lean_demand
        return lean_demand.run(execute=True)
    report, selected = _decision()
    if selected:
        try:
            queue.dispatch(selected)
        except (*queue.old.ERRORS, subprocess.SubprocessError):
            # The metadata write may have succeeded. Only an ACK resolves it.
            report.update(state="blocked", reason="dispatch_unknown", dispatched=None)
        else:
            report.update(state="dispatched", reason="awaiting_ack", dispatched=report["planned"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("backlog", "refill"), nargs="?", default="backlog")
    report = refill() if parser.parse_args().action == "refill" else backlog()
    print(json.dumps(report, sort_keys=True))
    return int(report["state"] == "blocked")


if __name__ == "__main__":
    raise SystemExit(main())
