"""One approved Lean batch per disposable VM. No idle VM, speculative launches or replay."""
from datetime import datetime
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import time
import zlib

import budget_policy
import cloud_trial as vm
from lab import mission, shift
from lab.providers import parse
from lab.store import digest, encode
from tools import lean_handoff as handoff, lean_queue_deploy as queue, lean_pool_cloud as pool
from tools import lean_queue_refill as refill, lean_queue_sources as sources
from tools import clock_agent_deploy as old, verification_sync as sync
from tools.clock_agent_deploy import _bytes, _read, require
from tools.lean_handoff import save

TEMPLATE = vm.BASE / "deploy/cloud-lean-on-demand.sh"
TEMPLATE_SHA = "fb13638b23b31927ca7ba2029a98c371fce985c681cec42b68b2f57f01a18dfa"
MINUTES = 10
CAP = 1
MACHINE = "n2-custom-30-245760"
ERRORS = (*old.ERRORS, subprocess.SubprocessError, sqlite3.Error)


def _resident():
    folder, base, job = old._lease()
    state = _read(handoff.path())
    stopped = _read(folder / "cpu-stopped.json")
    require(state["state"] == "retired" and stopped["instance"] == job["instance_id"]
            and stopped["at"] == state["stopped"] and job["started"] <= stopped["at"] <= time.time()
            and len(set(state["orders"])) == len(state["orders"]), "resident handoff incomplete")
    # A restored, older switch file must never turn a dispatched item into new work.
    invoices = set()
    for path in vm.ROOT.glob("*/plan.json"):
        key = path.parent.name
        if not re.fullmatch("[a-f0-9]{64}", key) or not _read(path).get("lean_demand"):
            continue
        # A plan can predate (or fail) its budget check. Only a grant or a
        # launch record is an invoice. An orphan send always blocks below.
        if (path.with_name("job.json").exists() or path.with_name("startup.sh").exists()
                or "cloud-trial/"+key in (shift.active() or {}).get("claims", {})):
            invoices.add(key)
    sent = {p.parent.parent.name for p in vm.ROOT.glob("*/*/sent.json")
            if re.fullmatch("[a-f0-9]{64}", p.parent.name)}
    require(sent <= invoices == set(state["orders"]), "incomplete on-demand ledger")
    return state, folder, base


def _invoice(key):
    folder, plan = vm._load(vm.ROOT, key)
    job = _read(folder / "job.json")
    require(plan["lean_demand"] is True and plan["machine"] == MACHINE
            and plan["agents"] is True and plan["minutes"] == MINUTES
            and plan["budget_usd"] == job["authorized_usd"] == CAP
            and plan["zone"] == vm.ZONE and job["decision"] == "approved" and job["key"] == key
            and digest(plan["script"].encode()) == plan["script_sha256"]
            and re.fullmatch("math-verify-[a-f0-9]{24}", plan["name"])
            and job["expires"] == job["started"] + MINUTES * 60)
    return folder, plan, job


def _record(plan, job):
    return dict(at=job["started"], deployment=plan["deployment"], instance=job["instance_id"],
                worker=plan.get("worker", queue.RESIDENT_WORKER), seats=queue.SEATS,
                expires=job["expires"], excluded=plan["excluded"])


def _check(folder, plan, job, row, now):
    run = job["run"]
    require(re.fullmatch("[0-9a-f]{64}", run) and row["run"] == run)
    path = folder/run
    signed = queue._validate(path, _record(plan,job), row, now)
    sent = _read(path/"sent.json")
    require(signed["previous"] is None and signed["tasks"] == plan["tasks"]
            and signed["invoice"] == folder.name and sent["run"] == run
            and sent["order"] == row["order"] and signed["start"] <= sent["at"] <= row["accepted"])
    return not row["active"] and len(row["ended"]) == len(plan["tasks"])


def _passed(row):
    return all(t["result"] and t["result"]["state"] == "verified" for t in row["ended"])


def _pool_batch(tasks):
    return bool(tasks) and all(t["target"] == queue.worker.POOL_TARGET for t in tasks)


def _items(tasks):
    if not _pool_batch(tasks):
        return queue._approved(tasks)
    pool.allowed()
    require(digest(_bytes(Path(queue.worker.__file__))) == queue.WORKER)
    return [dict(task=task, text=pool.source(task).decode()) for task in tasks]


def _settled(plan, job):
    # Only a confirmed terminal result can release the next batch. A Lean
    # error for a pool member does not invalidate its independent siblings.
    return job["state"] == "done" or (
        job["state"] == "failed" and _pool_batch(plan["tasks"])
        and ("run" in job or job.get("cancelled_before_send") is True))


def _counts(row):
    passed = sum(bool(t["result"] and t["result"]["state"] == "verified") for t in row["ended"])
    return passed, len(row["ended"]) - passed


def _remaining(state, folder):
    now = time.time()
    seal, install, groups = handoff.sealed(folder, now)
    require(seal == state["resident"], "resident ledger changed")
    completed, failed, cancelled = seal["completed"], 0, 0
    for task in pool.catalog(install["excluded"]):
        require(task["source"] not in groups)
        groups[task["source"]] = [task]
    for key in state["orders"]:
        work, plan, job = _invoice(key)
        require(_settled(plan, job) and job["cleanup"] == "deleted",
                "unresolved prior verification")
        if job.get("cancelled_before_send"):
            require("run" not in job and not any(work.glob("*/sent.json")))
            for item in plan["tasks"]:
                groups[item["source"]].remove(item)
            cancelled += len(plan["tasks"])
            continue
        row = _read(work / job["run"] / "receipt.json")
        require(_check(work, plan, job, row, now) and _passed(row) == (job["state"] == "done"))
        if _pool_batch(plan["tasks"]):
            require(job["receipt_sha256"] == digest(encode(row))
                    and all(t["result"] for t in row["ended"]))
        passed, errors = _counts(row)
        completed += passed
        failed += errors
        for item in plan["tasks"]:
            groups[item["source"]].remove(item)
    return install, groups, completed, failed, cancelled


def _select(groups, selected, *, screen=False):
    tasks = []
    for revision, group in groups.items():
        if not group or selected and revision not in selected:
            continue
        # Keep pinned manuscript orders separate from generated sources.
        if tasks and _pool_batch(tasks) != _pool_batch(group):
            continue
        if screen and _pool_batch(group):
            try:
                _reviews(group)
                _items(group)
            except ERRORS:
                # Preserve a damaged entry in the ledger without dispatching
                # it or denying the next independent input its own check.
                continue
        if len(tasks)+len(group) <= queue.SEATS:
            tasks.extend(group)
    require(not selected or set(selected) == {t["source"] for t in tasks}, "invalid selection")
    require(tasks or not any(groups.values()), "no admissible revision within capacity")
    return tasks


def _reviews(tasks):
    proof = _read(mission.PROOF)
    stamp = proof["reviews"][-1]["at"]
    reviews = {}
    for revision in sorted({t["source"] for t in tasks}):
        if _pool_batch(tasks):
            row = pool.metadata(revision)
        else:
            row = sources.metadata(revision)
            row["proof_scope"]["reviewed_at"] = stamp
        require(mission.related(row, proof), "missing proof scope")
        reviews[revision] = row
    return reviews


def _script(folder, install, deployment):
    public = old._openssl("pkey", "-in", folder/"clock-agent/private.pem", "-pubout")
    code = _bytes(Path(queue.worker.__file__))
    require(digest(public) == install["authority"] and digest(code) == queue.WORKER)
    script = _bytes(TEMPLATE)
    require(digest(script) == TEMPLATE_SHA, "unreviewed startup template")
    for name, value in dict(PUBLIC=old._b64(public), AUTHORITY=digest(public), WORKER=queue.WORKER,
                            CODE=old._b64(code), DEPLOYMENT=deployment).items():
        token = ("__"+name+"__").encode()
        require(token in script, "incomplete startup template")
        script = script.replace(token, value.encode())
    old._syntax(script)
    return script


def _allowed():
    require(not any((shift.LAB/p).exists() for p in ("STOP","stop","night-watch/STOP","night-watch/stop")),
            "research stopped")


def _propose(folder, base, install, tasks):
    _allowed()
    require(0 < len(tasks) <= queue.SEATS)
    items = _items(tasks)
    # Reject inputs that cannot fit a single signed metadata envelope before billing.
    raw = encode(items)
    require(len(raw) < 1_040_000 and len(zlib.compress(raw,9)) < 167000)
    reviews = _reviews(tasks)
    scope = dict(goal=mission.GOAL, reviewed_at=next(iter(reviews.values()))["proof_scope"]["reviewed_at"])
    for field in ("question","connection","stop"):
        scope[field] = " ".join(dict.fromkeys(r["proof_scope"][field] for r in reviews.values()))
    deployment = secrets.token_hex(32)
    script = _script(folder, install, deployment)
    plan = dict(lean_demand=True, agents=True, cli=base["cli"], project=base["project"],
                zone=vm.ZONE, machine=MACHINE, name="math-verify-"+secrets.token_hex(12),
                minutes=MINUTES, sessions=len(tasks), budget_usd=CAP, estimate_usd=0.35,
                deployment=deployment, worker=queue.WORKER, excluded=install["excluded"], tasks=tasks,
                script=script.decode(), script_sha256=digest(script), reviews=reviews, proof_scope=scope,
                summary="按需独立核验已批准的 Lean 依赖闭包，收齐回执后释放，最多十分钟。")
    require(mission.related(plan, _read(mission.PROOF)))
    return plan


def _service_invocation():
    """Keep service provenance separate from automatic budget approval."""
    invocation = os.environ.get("INVOCATION_ID", "")
    if os.environ.get("MATH_LEAN_REFILL_SERVICE") == "1" and re.fullmatch("[0-9a-f]{32}", invocation):
        return invocation
    return None


def _claim(state, plan):
    key = digest(encode(plan))
    folder = vm.ROOT / key
    receipt = budget_policy.receipt(dict(plan, state="pending"), cloud=True)
    with vm._lock(vm.ROOT):
        _allowed()
        if _pool_batch(plan["tasks"]):
            pool.allowed()
        require(state == _read(handoff.path()) and not folder.exists())
        grant = shift.active()
        if grant:
            require(time.time()+MINUTES*60+240 < grant["end"], "insufficient shift time")
        folder.mkdir(mode=0o700)
        save(folder/"plan.json", plan)
        shift.claim(folder, CAP*10**9)
        now = time.time()
        job = dict(receipt, decision="approved", key=key, time=now, started=now,
                   create_service=_service_invocation(),
                   state="creating", cleanup="automatic", expires=now+MINUTES*60)
        save(folder/"job.json", job)
        # Persist the only create attempt before contacting the provider.
        save(handoff.path(), dict(state, orders=state["orders"]+[key]))
    return folder, job


def _identity(plan, job):
    fields = ("id,name,status,machineType,metadata.items,serviceAccounts,lastStartTimestamp,"
              "scheduling.instanceTerminationAction,scheduling.maxRunDuration,"
              "resourceStatus.scheduling.terminationTimestamp")
    info = parse(vm._instance(plan, "describe", "--format=json("+fields+")", timeout=20))
    attrs = {r["key"]:r["value"] for r in info["metadata"]["items"]}
    started = datetime.fromisoformat(info["lastStartTimestamp"])
    deadline = datetime.fromisoformat(info["resourceStatus"]["scheduling"]["terminationTimestamp"])
    require(str(info["id"]) == job["instance_id"] and info["status"] == "RUNNING"
            and info["name"] == plan["name"] and not info.get("serviceAccounts")
            and info["machineType"].rsplit("/",1)[-1] == MACHINE
            and info["scheduling"]["instanceTerminationAction"] == "DELETE"
            and int(info["scheduling"]["maxRunDuration"]["seconds"]) == MINUTES*60
            and started.utcoffset() is not None and deadline.utcoffset() is not None
            and job["started"]-5 <= started.timestamp() <= time.time()+5
            and job["expires"]-5 <= deadline.timestamp() <= job["expires"]+240
            and job.get("boot",info["lastStartTimestamp"]) == info["lastStartTimestamp"]
            and len(attrs) == len(info["metadata"]["items"])
            and attrs.keys() <= {"block-project-ssh-keys", "startup-script", queue.ATTRIBUTE}
            and attrs["block-project-ssh-keys"].upper() == "TRUE"
            and digest(attrs["startup-script"].encode()) == plan["script_sha256"], "wrong verifier")
    return info["lastStartTimestamp"], attrs.get(queue.ATTRIBUTE)


def _send(folder, plan, job):
    """Bind one reviewed order to the fresh provider ID. Never repeat a send."""
    require(job["state"] == "booting" and "run" not in job)
    state, resident, base = _resident()
    require(state["orders"][-1] == folder.name and _invoice(folder.name) == (folder, plan, job))
    install, groups, *_ = _remaining(dict(state, orders=state["orders"][:-1]), resident)
    tasks = plan["tasks"]
    require(plan["worker"] == queue.WORKER
            and tasks == _select(groups, set(plan["reviews"])) and _reviews(tasks) == plan["reviews"]
            and install["excluded"] == plan["excluded"]
            and plan["script"].encode() == _script(resident, install, plan["deployment"])
            and all(base[k] == plan[k] for k in ("project","cli","zone","machine")))
    boot, current = _identity(plan, job)
    require(current is None and job["boot"] == boot, "unexpected existing metadata")
    record = _record(plan, job)
    request = dict(start=time.time(), previous=None, incremental_nusd=0, invoice=folder.name,
                   tasks=tasks, **{k: record[k] for k in queue.FIELDS})
    request["run"] = digest(encode(request))
    order = {k:request[k] for k in (*queue.FIELDS,"run","start","previous")}
    payload = encode(dict(order, items=_items(tasks)))
    require(len(payload) <= 1048576)
    body = zlib.compress(payload,9)
    packet = dict(body=old._b64(body),signature=old._b64(old._sign(resident/"clock-agent",body)))
    require(len(encode(packet)) <= 230000)
    _allowed()
    shift.require_mission(folder)
    shift.check(folder, CAP*10**9)
    require(time.time()+130 < job["expires"], "insufficient execution time")
    path = folder/request["run"]
    path.mkdir(mode=0o700)
    save(path/"plan.json", request)
    save(path/"order.json", packet)
    save(path/"sent.json", dict(run=request["run"],at=time.time(),order=digest(encode(packet))))
    job.update(run=request["run"],state="sent")
    save(folder/"job.json", job)
    try:
        vm._instance(plan, "add-metadata", "--metadata-from-file="+queue.ATTRIBUTE+"="+str(path/"order.json"),
                     timeout=45)
    except (OSError, subprocess.SubprocessError):
        # A timeout may be a successful dispatch. Only inspect the existing order.
        return


def _receive(folder, plan, job, text):
    path = folder/job["run"]/"receipt.json"
    now = time.time()
    prior = _read(path) if path.exists() else None
    if prior and _check(folder, plan, job, prior, now):
        return prior
    for raw in reversed(queue.FRAME.findall(text)):
        try:
            row = sync.unpack(raw)
            done = _check(folder, plan, job, row, now)
            if prior:
                if row["at"] <= prior["at"]:
                    continue
                queue._advance(prior, row)
        except old.ERRORS:
            continue
        save(path, row)
        if done:
            return _read(path)
        break
    return None


def _deleted(plan, job):
    """Recover a lost delete reply from an exact provider operation, never from absence."""
    suffix = f"/projects/{plan['project']}/zones/{plan['zone']}/instances/{plan['name']}"
    rows = parse(vm._command(plan["cli"], "compute", "operations", "list",
                            "--project="+plan["project"], "--filter=targetLink~'"+suffix+"$'",
                            "--format=json(targetId,targetLink,operationType,endTime,status,error)"))
    for row in rows:
        if (str(row.get("targetId")) == job["instance_id"] and str(row.get("targetLink")).endswith(suffix)
                and row.get("operationType") == "delete" and row.get("status") == "DONE"
                and not row.get("error")):
            stamp = datetime.fromisoformat(row["endTime"])
            if stamp.utcoffset() is not None and job["started"] <= stamp.timestamp() <= time.time()+5:
                return True
    return False


def _cleanup(folder, plan, job):
    # Only delete our own disposable machine. _cleanup rechecks the immutable ID.
    require(job["state"] in ("received","boot_failed") and job.get("instance_id"))
    if job["state"] == "received":
        row = _read(folder / job["run"] / "receipt.json")
        require(_check(folder, plan, job, row, time.time()))
        final = "done" if _passed(row) else "failed"
    else:
        require("run" not in job)
        final = "failed"
    requested = time.time()
    vm._cleanup(plan, job)
    if job["cleanup"] == "deleted":
        job.update(delete_requested=requested, delete_service=_service_invocation())
    elif _deleted(plan, job):
        job["cleanup"] = "deleted"
    if job["cleanup"] == "deleted":
        job.update(ended=time.time(),state=final)
        save(folder / "job.json", job)


def _monitor(folder, plan, job):
    """Recover by collecting only. An ambiguous send cannot relaunch."""
    if job["state"] == "creating":
        require(job.get("instance_id"), "unknown create outcome")
        boot, metadata = _identity(plan, job)
        require(metadata is None)
        job.update(state="booting",boot=boot)
        save(folder/"job.json", job)
    if job["state"] in ("received","boot_failed"):
        _cleanup(folder, plan, job)
        return
    require(job["state"] in ("booting","sent"))
    identity = plan["deployment"]+" "+job["instance_id"]
    ready = "LEAN_READY_V1 "+identity
    bound = False
    while time.time() < job["expires"]:
        if job["state"] == "booting" and _pool_batch(plan["tasks"]) and pool.paused():
            require("run" not in job and not any(folder.glob("*/sent.json")))
            job.update(state="boot_failed", cancelled_before_send=True)
            save(folder/"job.json", job)
            _cleanup(folder, plan, job)
            return
        if job["state"] == "booting" and time.time()+130 >= job["expires"]:
            job.update(state="boot_failed")
            save(folder/"job.json", job)
            _cleanup(folder, plan, job)
            return
        text = old._serial(plan)
        if job["state"] == "booting":
            if "LEAN_QUEUE_ERROR_V1 "+plan["deployment"] in text or "LEAN_QUEUE_INSTALL_ERROR_" in text:
                job.update(state="boot_failed")
                save(folder/"job.json", job)
                _cleanup(folder, plan, job)
                return
            if ready in text.splitlines():
                _send(folder, plan, job)
                continue
        else:
            if not bound:
                boot, metadata = _identity(plan, job)
                if metadata is None:
                    time.sleep(3)
                    continue
                require(boot == job["boot"] and metadata == _bytes(folder/job["run"]/"order.json").decode())
                bound = True
            row = _receive(folder,plan,job,text)
            if row:
                require(_check(folder,plan,job,row,time.time()))
                job.update(received=time.time(), state="received", receipt_sha256=digest(encode(row)))
                save(folder/"job.json",job)
                _cleanup(folder,plan,job)
                return
            if "LEAN_QUEUE_BLOCKED_V1 "+identity in text:
                job.update(state="unresolved")
                save(folder/"job.json",job)
                return
        time.sleep(3)
    job.update(state="unresolved")
    save(folder/"job.json",job)


def _run(state, resident, base, selected, *, execute, collect_only):
    report = dict(state="blocked", reason="unresolved", dispatched=0, planned=0,
                  completed=state["resident"]["completed"], remaining=None, mode="on_demand")
    if state["orders"]:
        folder, plan, job = _invoice(state["orders"][-1])
        require(all(base[k] == plan[k] for k in ("project","cli","zone","machine")))
        if not _settled(plan, job):
            if execute and (job["state"] in ("sent","received","boot_failed")
                            or (not collect_only and job.get("instance_id")
                                and job["state"] in ("creating","booting"))):
                _monitor(folder,plan,job)
            if not _settled(plan, job):
                return dict(report, reason=job["state"], grant=folder.name[:12])
    install, groups, completed, failed, cancelled = _remaining(state, resident)
    tasks = _select(groups, selected, screen=True)
    remaining = sum(map(len, groups.values()))
    report.update(completed=completed, remaining=remaining, approved=remaining+completed+failed+cancelled,
                  sent=completed+failed, failed=failed, sources=len(groups), planned=len(tasks))
    if cancelled:
        report.update(cancelled=cancelled)
    if not tasks:
        return dict(report, state="empty", reason="no_new_tasks")
    _allowed()
    _reviews(tasks)
    _items(tasks)
    if not execute or collect_only:
        return dict(report,state="ready",reason="approved")
    plan = _propose(resident,base,install,tasks)
    folder, job = _claim(state,plan)
    # If create fails or its response is lost, 'creating' is a durable stop:
    # the provider deadline still applies and there is no second create.
    job["instance_id"] = vm._create(folder, plan)
    save(folder/"job.json", job)
    _monitor(folder,plan,job)
    report.update(grant=folder.name[:12], dispatched=len(tasks) if job.get("run") else 0)
    if not _settled(plan, job):
        return dict(report, reason=job["state"])
    if job.get("cancelled_before_send"):
        return dict(report, state="done", reason="cancelled", cancelled=cancelled+len(tasks),
                    remaining=remaining-len(tasks))
    passed, errors = _counts(_read(folder / job["run"] / "receipt.json"))
    return dict(report, state="done", reason="verified" if not errors else "lean_failure",
                completed=completed+passed, failed=failed+errors,
                sent=completed+failed+len(tasks), remaining=remaining-len(tasks))


def run(*, execute=False, selected=(), collect_only=False):
    """A read-only preview never contacts GCE. All writes share one controller lock."""
    def decide():
        return _run(*_resident(), selected, execute=execute, collect_only=collect_only)
    try:
        if execute:
            folder = vm.ROOT / "lean-demand"
            folder.mkdir(mode=0o700, exist_ok=True)
            with vm._lock(folder):
                return decide()
        return decide()
    except ERRORS as exc:
        return dict(state="blocked", reason="invalid_evidence_or_cloud_error", error=type(exc).__name__,
                    mode="on_demand", dispatched=None)


def display(now):
    from tools import release_watch, knowledge_feed
    release = release_watch.read(now)
    feed = knowledge_feed.read()
    current = sum(s["state"] == "ok" for s in feed["sources"])
    status = dict(mode="on_demand", live=False, feeds=current, changed=release["changed"],
                  release=release, verified=None, peak=None, seconds=None, expires=None)
    state, _, _ = _resident()
    status.update(state="idle", verified=state["resident"]["completed"])
    for key in state["orders"]:
        folder, plan, job = _invoice(key)
        if _settled(plan, job):
            if job.get("cancelled_before_send"):
                continue
            row = _read(folder/job["run"]/"receipt.json")
            require(_check(folder,plan,job,row,now) and _passed(row) == (job["state"] == "done"))
            status["verified"] += _counts(row)[0]
        else:
            status.update(state=job["state"], expires=job["expires"])
            if job["state"] == "sent":
                path = folder/job["run"]/"receipt.json"
                if path.is_file():
                    row = _read(path)
                    terminal = _check(folder,plan,job,row,now)
                    status["live"] = (not terminal and now < job["expires"]
                                      and now-row["at"] <= queue.FRESH)
    return status
