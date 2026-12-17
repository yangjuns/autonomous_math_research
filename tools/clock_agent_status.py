"""Read the local mirror of one leased Lean checker. Never poll the VM here."""
from pathlib import Path

from lab.providers import integer, parse
from lab.store import digest, encode
from tools import clock_agent_worker as worker
from tools.experiment_status import DIGEST, FRESH
from tools.vm_registry import _time


def _require(ok):
    if not ok:
        raise ValueError("unverified clock agent receipt")


def _bytes(path):
    _require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1)
    return path.read_bytes()


def _read(path):
    return parse(_bytes(path))


def _optional(path):
    if not path.exists() and not path.is_symlink():
        return None
    record = _read(path)
    _require(isinstance(record, dict))
    return record


def _deployment(folder, key, job, now):
    path = folder / "clock-agent"
    install = _read(path / "installation.json")
    from tools import clock_agent_deploy as deploy
    lease = _read(folder / "plan.json")
    start, expires = job["started"], job["expires"]
    _require(digest(encode(lease)) == key == job["key"] == deploy.LEASE and lease["verification"] is True
             and digest(encode(job)) == deploy.JOB
             and job["decision"] == "approved" and job["cleanup"] == "automatic"
             and isinstance(job["instance_id"], str) and job["instance_id"].isdigit()
             and _time(start) and _time(expires) and start <= now
             and expires == start + 60 * integer(lease["minutes"], 1))
    signed = {k: v for k, v in install.items() if k not in ("deployment", "startup")}
    _require(install["lease"] == key and install["instance"] == job["instance_id"]
             and install["expires"] == expires and digest(encode(signed)) == install["deployment"]
             and install["previous"] == deploy.PRIOR and integer(install["incremental_nusd"]) == 0
             and _time(install["at"]) and start <= install["at"] <= now and install["at"] < expires)
    for name, field in (("startup.sh", "startup"), ("worker.py", "worker"), ("Main.lean", "source")):
        _require(digest(_bytes(path / name)) == install[field])
    _require(install["worker"] == digest(_bytes(Path(worker.__file__))) == deploy.WORKER
             and install["source"] == digest(_bytes(worker.SOURCE)) == deploy.SOURCE)
    return install


def _plan(plan, install, now):
    _require(plan["key"] == install["lease"] and integer(plan["incremental_nusd"]) == 0
             and all(plan[k] == install[k] for k in ("deployment", "instance", "expires", "source", "worker"))
             and _time(plan["start"]) and install["at"] <= plan["start"] <= now
             and plan["start"] < plan["expires"] and DIGEST.fullmatch(plan["run"])
             and digest(encode({k: v for k, v in plan.items() if k != "run"})) == plan["run"])
    scope = plan["proof_scope"]
    links = ("plan", "step") if "plan" in scope or "step" in scope else ("reviewed_at",)
    _require(scope["goal"] == "P vs NP" and all(
        isinstance(scope[k], str) and scope[k].strip() for k in ("question", "connection", "stop", *links)))
    catalog = worker.catalog(_bytes(worker.SOURCE))
    tasks = plan["tasks"]
    _require(isinstance(tasks, list) and 0 < len(tasks) <= len(catalog))
    indexes = [integer(task["index"], 0, len(catalog) - 1) for task in tasks]
    _require(sorted(set(indexes)) == indexes and tasks == [catalog[i] for i in indexes])


def _status(install, job, heartbeat, plan, data, now):
    # The installation manifest is written before deployment. Only a matching
    # VM heartbeat establishes that the startup script actually ran.
    expires, at = job["expires"], heartbeat["at"]
    _require(all(heartbeat[k] == install[k] for k in ("deployment", "instance", "expires"))
             and _time(at) and install["at"] <= at <= now and at < expires
             and heartbeat["state"] in ("idle", "running", "done", "blocked"))
    total = None
    if plan is not None:
        _plan(plan, install, now)
        total = len(plan["tasks"])
    if heartbeat["run"] is not None:
        _require(plan is not None and heartbeat["run"] == plan["run"] and at >= plan["start"])
    else:
        _require(heartbeat["state"] in ("idle", "blocked"))
    fresh = job["state"] == "running" and now < expires and now - at <= FRESH
    blocked = heartbeat["state"] == "blocked"
    state = "failed" if blocked else "installed" if fresh else "stale"
    report = dict(state=state, active=None, completed=None, total=total, failed=None, at=at, expires=expires)
    if data is None:
        return report

    # The deployment validator checks each exact source fragment, Lean output,
    # timestamps and task identity. A heartbeat alone never supplies a count.
    from tools.clock_agent_deploy import validate
    _require(plan is not None and heartbeat["run"] == plan["run"] == data["run"]
             and _time(data["at"]) and plan["start"] <= data["at"] <= at)
    validate(plan, data, now)
    completed = sum(row["state"] == "verified" for row in data["ended"])
    failed = sum(row["state"] in ("failed", "timeout") for row in data["ended"])
    _require(completed + failed == len(data["ended"]) and type(data["drained"]) is bool
             and data["drained"] == (completed + failed == total)
             and (blocked or heartbeat["state"] == ("done" if data["drained"] else "running")))
    report.update(completed=completed, failed=failed, at=data["at"])
    if data["drained"]:
        _require(not data["active"])
        report.update(state="failed" if failed else "done", active=0)
    elif blocked:
        report.update(at=at)
    elif (not fresh or now - data["at"] > FRESH or heartbeat["state"] != "running"
          or any(now - row["start"] > 90 for row in data["active"])):
        report.update(state="stale")
    elif data["active"]:
        report.update(state="active", active=len(data["active"]))
    return report


def read(root, now):
    """Return only verified counts and times. Unavailable evidence never implies zero work."""
    try:
        _require(_time(now))
        pointer = Path(root).absolute() / "verification30.json"
        key = _read(pointer)
        _require(DIGEST.fullmatch(key))
        folder = pointer.parent / key
        path = folder / "clock-agent"
        job = _read(folder / "job.json")
        install = _deployment(folder, key, job, now)
        heartbeat = _read(path / "heartbeat.json")
        plan = _optional(path / "plan.json")
        data = _optional(path / "receipt.json")
        report = _status(install, job, heartbeat, plan, data, now)
        _require(_read(pointer) == key and _read(folder / "job.json") == job
                 and _read(path / "installation.json") == install and _optional(path / "plan.json") == plan
                 and _read(path / "heartbeat.json") == heartbeat and _optional(path / "receipt.json") == data)
        return report
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, ImportError,
            RuntimeError, OverflowError, RecursionError):
        return dict(state="unavailable", active=None, completed=None, total=None, failed=None,
                    at=None, expires=None)
