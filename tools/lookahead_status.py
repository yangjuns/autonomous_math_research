"""Read-only projection of finite combinatorial counterexample searches on the leased VM."""
from collections import Counter
import hashlib
from math import fsum
from pathlib import Path
import re

import cloud_trial
from lab.providers import integer
from tools.experiment_status import DIGEST, FRESH
from tools.vm_registry import _time


SEATS = 10
LABEL = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff0-9 ·-]{1,40}")
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError, RuntimeError)


def _require(ok):
    if not ok:
        raise ValueError("invalid counterexample search telemetry")


def _agent(run, row, label):
    seat, start, progress = row["seat"], row["start"], row["progress"]
    ident = hashlib.sha256(f"lookahead:{run}:{row['id']}".encode()).hexdigest()[:8]
    step = f"已搜索 {row['steps']} 步"
    return dict(id=ident, kind="lookahead", name=f"反例搜索程序 {seat + 1:02}", model="组合反例搜索程序",
                department="效率部", role="子 Agent", location="cloud_vm", parent=None,
                task=f"{label} · {step}", work="research", state="running", status="工作中",
                start=start, end=None, events=[[progress, step], [start, "云端组合反例搜索开始"]])


def _replay(plan, data, now):
    run, start, expires, at = plan["run"], plan["start"], plan["expires"], data["at"]
    _require(DIGEST.fullmatch(run) and data["run"] == run and DIGEST.fullmatch(plan["key"])
             and isinstance(plan["instance"], str) and plan["instance"].strip()
             and data.get("instance", plan["instance"]) == plan["instance"]
             and data.get("key", plan["key"]) == plan["key"]
             and integer(plan["seats"]) == integer(data.get("seats", SEATS)) == SEATS
             and all(map(_time, (start, expires, at, now))) and start <= at <= now and at < expires)
    tasks, active, ended, drained = plan["tasks"], data["active"], data["ended"], data["drained"]
    _require(isinstance(tasks, list) and tasks and isinstance(active, list) and len(active) <= SEATS
             and isinstance(ended, list) and len(active) + len(ended) <= len(tasks)
             and type(drained) is bool and drained == (len(ended) == len(tasks)))
    labels = {}
    for task in tasks:
        ident, label = task["id"], task["label"]
        _require(DIGEST.fullmatch(ident) and ident not in labels and LABEL.fullmatch(label) and label.strip())
        labels[ident] = label

    live = not drained and now < expires and now - at <= FRESH
    seen, tracks, events, agents = set(), set(), [], []
    max_steps = integer(plan["limit"], 1) + 1 if "limit" in plan else 10**15
    outcomes = Counter()
    for finished, rows in ((True, ended), (False, active)):
        for row in rows:
            ident, began = row["id"], row["start"]
            seat = integer(row["seat"], 0, SEATS - 1)
            integer(row["steps"], 1, max_steps)
            _require(ident in labels and ident not in seen and row.get("run", run) == run
                     and _time(began) and start <= began <= at)
            seen.add(ident)
            events.append((began, 1, seat))
            if finished:
                end, state = row["end"], row["state"]
                _require(state in ("exhausted", "witness", "failed") and _time(end) and began < end <= at)
                outcomes[state] += 1
                events.append((end, -1, seat))
            else:
                progress = row["progress"]
                _require(_time(progress) and began <= progress <= at and row.get("end") is None
                         and row.get("state", "search") in ("search", "running"))
                if live and now - progress <= FRESH:
                    tracks.add(labels[ident])
                    agents.append(_agent(run, row, labels[ident]))

    # Half-open intervals let a new task start at the instant its predecessor closes.
    busy, used = set(), set()
    peak = 0
    events.sort()
    previous = None
    weighted, full = [], []
    for stamp, delta, seat in events:
        if drained and previous is not None:
            # The seats occupied before this event worked throughout [previous, stamp).
            interval = stamp - previous
            weighted.append(len(busy) * interval)
            if len(busy) == SEATS:
                full.append(interval)
        previous = stamp
        if delta < 0:
            busy.remove(seat)
        else:
            _require(seat not in busy)
            busy.add(seat)
            used.add(seat)
            peak = max(peak, len(busy))
    refilled = len(seen) - len(used)
    _require(integer(data["peak"]) == peak and integer(data["replenished"]) == refilled
             and len({a["id"] for a in agents}) == len(agents))
    queued = len(tasks) - len(seen)
    queue = dict(published=len(tasks), ready=queued, busy=len(busy), reviewing=0,
                 dead=0, retries=0, remaining=0, batches=1, review_slots=0, producer_at=at)
    # A finite witness is only a candidate. Independent acceptance is outside this feed.
    found, exhausted = outcomes["witness"], outcomes["exhausted"]
    summary = dict(kind="lookahead", live=live, at=at, seats=SEATS, queue=queue, tasks=len(tasks),
                   active=len(agents), queued=queued, delivered=found + exhausted, refilled=refilled,
                   checked=0, peak=peak, expires=expires, failed=outcomes["failed"],
                   tracks=len(tracks), sources=len(set(labels.values())), found=found,
                   exhausted=exhausted, drained=drained)
    if drained:
        # Include idle gaps and failed attempts, excluding setup and reporting delays.
        elapsed = events[-1][0] - events[0][0]
        summary["concurrency"] = dict(elapsed_seconds=elapsed, average=fsum(weighted) / elapsed,
                                      full_seconds=fsum(full))
    return summary, agents


def read_validated(plan, data, now):
    """Replay one local plan and packet. Raise ValueError for an inconsistent packet."""
    try:
        return _replay(plan, data, now)
    except ERRORS:
        raise ValueError("invalid counterexample search telemetry") from None


def _read(path):
    _require(path.resolve() == path and path.is_file())
    return cloud_trial.read(path)


def _absent(root):
    # A lost or redirected VM pointer cannot switch the display back to an
    # unrelated previous search while this deployment still has a plan.
    return (None, []) if any(root.glob("*/lookahead/plan.json")) else None


def read(root, now):
    """Only a missing plan permits fallback. An unverifiable deployment stays unknown."""
    try:
        root = Path(root).absolute()
        pointer = root / "verification30.json"
        if not pointer.exists() and not pointer.is_symlink():
            return _absent(root)
        key = _read(pointer)
        _require(DIGEST.fullmatch(key))
        path = root / key / "lookahead" / "plan.json"
        if not path.exists() and not path.is_symlink():
            return _absent(root)
        plan = _read(path)
        original = root / key / "plan.json"
        _require(original.resolve() == original and original.is_file())
        folder, lease = cloud_trial._load(root, key)
        job = _read(folder / "job.json")
        _require(lease["verification"] is True and job["decision"] == "approved"
                 and job["state"] == "running" and key == job["key"] == plan["key"]
                 and job["instance_id"] == plan["instance"] and _time(job["started"])
                 and _time(job["expires"]) and _time(plan["start"]) and job["started"] <= plan["start"]
                 and job["expires"] == plan["expires"] <= job["started"] + integer(lease["minutes"], 1) * 60)
        data = _read(path.with_name("live.json"))
        if "source" in plan or path.with_name("handoff.json").exists():
            # The deployment protocol also binds the entire plan to run and checks
            # the two search outcomes. Its validator calls read_validated above.
            from tools import lookahead_cloud
            _require(DIGEST.fullmatch(plan["source"]) and integer(plan["incremental_nusd"]) == 0)
            lookahead_cloud.validate(plan, data, now)
        result = read_validated(plan, data, now)
        _require(_read(pointer) == key and _read(path) == plan and _read(folder / "job.json") == job)
        return result
    except ERRORS:
        return None, []
