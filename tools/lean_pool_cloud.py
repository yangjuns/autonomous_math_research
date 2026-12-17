"""Admit reviewed single-theorem sources to the disposable Lean queue.

A registration names an authenticated formalization. It cannot supply Lean
text to the VM. Both proposal and dispatch load it from the original ledger.
Only the existing demand controller may claim money or contact a provider.
"""
import os
import time

import cloud_trial as vm
from lab import mission, shift
from lab.store import digest, encode
from tools import lean_handoff, lean_queue_worker as worker
from tools.clock_agent_deploy import _read, require


def _directory():
    return vm.ROOT / "lean-demand" / "pool"


def _path(uid):
    require(isinstance(uid, str) and worker.SHA.fullmatch(uid), "invalid pool identity")
    return _directory() / (uid + ".json")


def _material(uid):
    from tools import lean_pool, lean_pool_content

    entry = lean_pool.cloud_material(uid)
    require(entry["uid"] == uid and worker.SHA.fullmatch(entry["grant"])
            and worker.SHA.fullmatch(entry["evidence"])
            and lean_pool_content.check_source(entry["source"]) == entry["source"])
    data = entry["source"].encode()
    task = dict(source=uid, fragment=digest(data), target=worker.POOL_TARGET, axioms=list(worker.AXIOMS))
    worker.check(task, data)
    metadata = dict(title="已复审命题的完整 Lean 核验", grant=entry["grant"],
                    evidence=entry["evidence"], proof_scope=entry["scope"])
    return dict(task=task, metadata=metadata), data


def submit(uid):
    """Deduplicate both the review identity and the exact file across reviews."""
    path = _path(uid)
    record, _ = _material(uid)
    require(lean_handoff.switched(), "only disposable verification is authorized")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(path.parent.resolve() == path.parent)
    with vm._lock(path.parent):
        if os.path.lexists(path):
            require(record == _read(path), "formalization changed after submission")
        else:
            require(mission.related(record["metadata"], _read(mission.PROOF)), "stale review")
            for prior in path.parent.glob("*.json"):
                if _read(prior)["task"]["fragment"] == record["task"]["fragment"]:
                    return dict(state="failed", reason="duplicate")
            lean_handoff.save(path, record)
    return dict(state="waiting")


def catalog(excluded):
    """Only the disposable queue can see this catalog. Keep the resident seal static."""
    seen = set(excluded)
    for path in sorted(_directory().glob("*.json")):
        task = _read(path)["task"]
        require(_path(task["source"]) == path and task["target"] == worker.POOL_TARGET
                and task["fragment"] not in seen and task["axioms"] == list(worker.AXIOMS))
        seen.add(task["fragment"])
        yield task


def source(task):
    path = _path(task["source"])
    record, data = _material(task["source"])
    require(record == _read(path) and task == record["task"], "unapproved pool task")
    return data


def metadata(uid):
    row = _read(_path(uid))
    require(row["task"]["source"] == uid)
    return row["metadata"]


def allowed():
    require(not paused(), "pool paused")


def paused():
    return os.path.lexists(shift.LAB / "lean-pool/PAUSE")


def status(uid):
    """Local readback. Missing receipts and foreign/modified evidence never pass."""
    from tools import lean_demand as demand

    try:
        path = _path(uid)
        if not os.path.lexists(path):
            return dict(state="waiting", reason="unregistered")
        record, _ = _material(uid)
        require(_read(path) == record)
        task = record["task"]
        state, _, base = demand._resident()
        match = None
        for key in state["orders"]:
            folder, plan, job = demand._invoice(key)
            for item in plan["tasks"]:
                if item["source"] == uid:
                    require(match is None and item == task and plan["reviews"][uid] == record["metadata"]
                            and all(plan[k] == base[k] for k in ("project", "cli", "machine", "zone")))
                    match = folder, plan, job
                else:
                    require(item["fragment"] != task["fragment"], "duplicate dispatch")
        if match is None:
            require(mission.related(record["metadata"], _read(mission.PROOF)), "stale review")
            return dict(state="waiting")
        folder, plan, job = match
        now = time.time()
        if job["state"] in ("creating", "booting", "sent", "received"):
            return dict(state="busy" if now < job["expires"] else "blocked")
        require(job["state"] in ("done", "failed") and job["cleanup"] == "deleted")
        if "run" not in job:
            return dict(state="failed", reason="cancelled" if job.get("cancelled_before_send") else "startup")
        row = _read(folder / job["run"] / "receipt.json")
        require(demand._check(folder, plan, job, row, now)
                and job["receipt_sha256"] == digest(encode(row))
                and (job["state"] == "done") == demand._passed(row)
                and row["at"] <= job["received"] <= job["ended"] <= now)
        ident = worker.task_id(task)
        end, = (item for item in row["ended"] if item["id"] == ident)
        result = end["result"]
        require(worker.validate(task, result))
        if result["state"] != "verified":
            return dict(state="failed", reason=result["diagnostic"]["code"])
        return dict(state="verified", evidence=digest(encode(dict(
            invoice=folder.name, task=ident, job=job, receipt=row))))
    except demand.ERRORS:
        return dict(state="blocked", reason="invalid_evidence")
