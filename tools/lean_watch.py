"""Observe one approved verifier from WSL without dispatch or VM write access."""
from datetime import datetime
import re
import subprocess
import time

from lab.providers import parse
from tools import cost_usage, lean_demand as demand
from tools.clock_agent_deploy import _read, require

REPORT = demand.vm.ROOT / "lean-demand" / "next-verification.json"
GRACE = 120


def local_time(stamp):
    return datetime.fromtimestamp(stamp).astimezone().isoformat(timespec="seconds")


def timestamp(value):
    date = datetime.fromisoformat(value)
    require(date.utcoffset() is not None)
    return date.timestamp()


def operations(plan, job):
    """Read exact zonal operations, never infer deletion from a failed describe."""
    project, zone, name = (plan[k] for k in ("project", "zone", "name"))
    suffix = f"/projects/{project}/zones/{zone}/instances/{name}"
    rows = parse(cost_usage._gcloud(
        "compute", "operations", "list", "--project="+project, "--filter=targetLink~'"+suffix+"$'",
        "--format=json(targetId,targetLink,operationType,status,insertTime,endTime,error)"))
    require(isinstance(rows, list))
    result = {}
    ids = set()
    for op in rows:
        kind = op.get("operationType")
        if (kind not in ("insert", "delete") or op.get("status") != "DONE"
                or not str(op.get("targetLink")).endswith(suffix)):
            continue
        start, end = timestamp(op["insertTime"]), timestamp(op["endTime"])
        if start < job["started"]-5:
            continue
        require(start <= end <= time.time()+5)
        ident = str(op.get("targetId", ""))
        if job.get("instance_id") and ident != job["instance_id"]:
            continue
        if op.get("error"):
            if kind == "insert":
                result["insert_failed"] = True
            continue
        require(re.fullmatch(r"[1-9][0-9]*", ident) and kind not in result)
        ids.add(ident)
        result[kind] = (start, end)
    require(len(ids) <= 1)
    if ids:
        result["id"] = ids.pop()
    if "delete" in result or result.get("insert_failed"):
        listing = parse(cost_usage._gcloud("compute", "instances", "list", "--project="+project,
                        "--zones="+zone, "--filter=name="+name, "--format=json(id,name,status)"))
        require(isinstance(listing, list))
        result["absent"] = listing == []
    return result


def idle_status(record, now):
    queue = demand.run()
    units = subprocess.run(["systemctl", "--user", "show", "-p", "ActiveState", "--value",
                            "math-research-lean-refill.timer", "math-research-lean-refill.path"],
                           capture_output=True, check=True, text=True, timeout=8)
    if units.stdout.split() != ["active", "active"]:
        return "Automatic launch trigger is inactive"
    if queue["state"] == "empty":
        record.pop("ready_since", None)
        return "Waiting for the next approved Lean verification"
    if queue["state"] == "ready":
        if now-record.setdefault("ready_since", now) < GRACE:
            return "Approved work pending launch"
        return "Approved work has waited over two minutes for launch"
    return "The Lean queue is blocked before launch"


def observe(record, now):
    """Pin the first new invoice even if multiple runs finished while offline."""
    orders = _read(demand.handoff.path())["orders"]
    previous = record["previous"]
    require(orders[:len(previous)] == previous)
    if len(orders) == len(previous):
        require("invoice" not in record)
        if now-record.get("checked_queue", 0) >= 60:
            message = idle_status(record, now)
            record.update(checked_queue=now, detail=message, status="waiting")
            if not message.startswith(("Waiting", "Approved work pending")):
                record["status"] = "review"
        return
    key = orders[len(previous)]
    require(record.setdefault("invoice", key) == key)
    state, _, base = demand._resident()
    require(state["orders"][len(previous)] == key)
    folder, plan, job = demand._invoice(key)
    require(all(plan[k] == base[k] for k in ("project","zone","machine","cli")))
    require(job["started"] >= record["armed"]-5)
    phase = job["state"]
    record.update(controller=phase, tasks=len(plan["tasks"]), claimed=local_time(job["started"]),
                  status="monitoring", detail="Waiting for provider and Lean receipts")
    if job.get("instance_id"):
        record["instance_id"] = job["instance_id"]
    if job.get("boot"):
        record["boot"] = local_time(timestamp(job["boot"]))
    if job.get("received"):
        row = _read(folder/job["run"]/"receipt.json")
        require(demand._check(folder, plan, job, row, now))
        require(row["at"] <= job["received"] <= now)
        record.update(received=local_time(job["received"]), verified=sum(
            bool(t["result"] and t["result"]["state"] == "verified") for t in row["ended"]))
    # No GCE queries while idle. During a run, sample creation once, then wait
    # for the controller to finish, a failure, or the time limit.
    if (phase in ("creating","booting","sent") and now < job["expires"]
            and (("created" in record and job.get("instance_id") and phase != "creating")
                 or not job.get("instance_id") and now-job["started"] < 240)):
        return
    ops = operations(plan, job)
    if "insert" in ops:
        record.update(created=local_time(ops["insert"][1]), provider_id=ops["id"])
    if ops.get("insert_failed") and ops.get("absent") and "insert" not in ops:
        record.update(status="review", detail="Provider rejected VM creation", finished=True)
        return
    if "delete" not in ops or not ops["absent"]:
        if (phase in ("unresolved", "failed", "boot_failed") or now >= job["expires"]
                or phase == "creating" and now-job["started"] >= 245
                or now-job.get("received", now) >= GRACE):
            record.update(status="review", detail="Automatic startup or VM deletion is unconfirmed")
        return
    removal, deleted = ops["delete"]
    record.update(delete_started=local_time(removal), deleted=local_time(deleted), absent=True)
    if "insert" in ops:
        require(ops["insert"][1] <= removal)
        record["lifetime_seconds"] = round(deleted-ops["insert"][1], 2)
    if "insert" not in ops or phase not in ("done","failed"):
        if now < max(deleted+GRACE, job["expires"] if phase == "sent" else 0):
            return
    # A provider timeout, manual cleanup or recovered missing ID is not a
    # successful automatic cycle even if the machine is now gone.
    direct = (phase == "done" and job.get("cleanup") == "deleted"
              and job.get("instance_id") == ops["id"] and "insert" in ops
              and all(re.fullmatch("[0-9a-f]{32}", job.get(k) or "")
                      for k in ("create_service","delete_service"))
              and record.get("verified") == len(plan["tasks"]) > 0
              and ops["insert"][1] <= job["received"]+5
              and job["started"]-5 <= timestamp(job["boot"]) <= job["received"]
              <= job["delete_requested"] <= removal+5 and removal <= job["ended"]+5)
    if direct:
        record.update(status="passed", detail="Automatic launch, Lean verification and deletion confirmed",
                      cleanup_seconds=round(max(0, deleted-job["received"]), 2), finished=True)
    else:
        record.update(status="released", detail="VM deleted. Automatic cycle or verification needs review",
                      finished=True)


def tick(record):
    from tools.lean_watch_notify import notify
    now = time.time()
    before = record.copy()
    try:
        if not record.get("finished"):
            observe(record, now)
        record.pop("error_since", None)
        record.pop("error", None)
    except demand.ERRORS as exc:
        record["error"] = type(exc).__name__
        record.update(status="monitoring", detail="Evidence unavailable. Retrying read-only checks")
        if now-record.setdefault("error_since", now) >= GRACE:
            record.update(status="review", detail="Watcher cannot validate provider or controller evidence")
    if record != before:
        record["updated"] = local_time(time.time())
        demand.save(REPORT, record)
        print(record["updated"], record["detail"], flush=True)
    event = record["status"]
    if (event in {"passed","released","review"} and event not in record["notifications"]
            and record.get("failures", {}).get(event, 0) < 3):
        if notify(event):
            record["notifications"].append(event)
            record.pop("notification_error", None)
        else:
            record["notification_error"] = local_time(time.time())
            failures = record.setdefault("failures", {})
            failures[event] = failures.get(event, 0) + 1
        demand.save(REPORT, record)


def main():
    record = _read(REPORT)
    while True:
        tick(record)
        if record.get("finished") and (record["status"] in record["notifications"]
                or record.get("failures", {}).get(record["status"], 0) >= 3):
            return
        time.sleep(60 if record["status"] in ("review","released","passed") else 10)


if __name__ == "__main__":
    main()
