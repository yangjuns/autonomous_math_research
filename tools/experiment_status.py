"""Read-only, lease-bound telemetry from autonomous Lean searches on the verification VM."""

import hashlib
import re

import cloud_trial
from lab.providers import integer
from tools.vm_registry import _time


LEGACY_SEATS = 12
REVIEW_SLOTS = {LEGACY_SEATS: 3, 120: 30}
FRESH = 35
DIGEST = re.compile("[a-f0-9]{64}")
GROUP = re.compile("[a-z][a-z-]{0,79}")
LEMMA = re.compile("[A-Za-z_][A-Za-z0-9_']{0,159}")


def _active(rows, run, start, at, now, capacity):
    """Only a fresh search step is evidence of work. A new snapshot alone is insufficient."""
    agents, seats, ids, groups = [], set(), set(), set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        ident, seat = row.get("id"), row.get("seat")
        group, lemma = row.get("group"), row.get("lemma")
        began, progress, steps = row.get("start"), row.get("progress"), row.get("steps")
        if not (row.get("run", run) == run and isinstance(ident, str) and DIGEST.fullmatch(ident)
                and row.get("state", "search") == "search" and row.get("end") is None
                and type(seat) is int and 0 <= seat < capacity and seat not in seats
                and isinstance(group, str) and GROUP.fullmatch(group)
                and isinstance(lemma, str) and LEMMA.fullmatch(lemma)
                and _time(began) and _time(progress) and start <= began <= progress <= at
                and now - progress <= FRESH and type(steps) is int and 1 <= steps <= 10**15):
            continue
        public_id = hashlib.sha256(f"proof:{run}:{ident}".encode()).hexdigest()[:8]
        if public_id in ids:
            continue
        ids.add(public_id)
        seats.add(seat)
        groups.add(group)
        agents.append(dict(
            id=public_id, name=f"证明程序 {seat + 1:02}", model="Lean 4.19 · 自主证明程序",
            department="效率部", role="子 Agent", location="cloud_vm", parent=None,
            task=f"{group} · {lemma} · 已搜索 {steps} 步", work="research",
            state="running", status="工作中", start=began, end=None,
            events=[[progress, f"已搜索 {steps} 步"], [began, "云端证明搜索开始"]],
        ))
    return agents, len(groups)


def _read(root, now):
    from tools import lookahead_status
    current = lookahead_status.read(root, now)
    if current is not None:
        return current
    try:
        key = cloud_trial.read(root / "verification30.json")
        folder, plan = cloud_trial._load(root, key)
        if plan["verification"] is not True:
            return None, []
        job = cloud_trial.read(folder / "job.json")
        pool = cloud_trial.read(folder / "proof-pool.json")
        data = cloud_trial.read(folder / "proof-live.json")
        instance, run = job["instance_id"], pool["run"]
        started, expires, start, at = job["started"], job["expires"], pool["start"], data["at"]
        if not (job["key"] == key and job["decision"] == "approved"
                and isinstance(instance, str) and instance.strip() and pool["instance"] == instance
                and DIGEST.fullmatch(run) and data["run"] == run
                and all(map(_time, (started, start, at, now, expires, pool["expires"])))
                and started <= start <= at <= now and at < expires == pool["expires"]):
            return None, []
        if "minutes" in plan and expires > started + 60 * integer(plan["minutes"], 1):
            return None, []
        rows, seats = data["active"], integer(data["seats"])
        if not (seats in REVIEW_SLOTS and integer(pool.get("seats", LEGACY_SEATS)) == seats
                and isinstance(rows, list) and len(rows) <= seats
                and type(data["drained"]) is bool):
            return None, []
        for field in ("tasks", "sources", "pending", "refilled", "checked", "found", "exhausted", "failed"):
            integer(data[field])
        integer(data["peak"], 0, seats)
        # Both original rewrite installers predate the maintenance flag.
        legacy = seats == LEGACY_SEATS and bool(pool.get("bundle") or pool.get("source"))
        maintenance = pool.get("maintenance", legacy)
        stopped = pool.get("stopped")
        if type(maintenance) is not bool or (stopped is not None and
                (not _time(stopped) or not at <= stopped <= now or stopped >= expires)):
            return None, []
        maintenance = maintenance or stopped is not None
        live = (not maintenance and job["state"] == "running" and now < expires
                and now - at <= FRESH and not data["drained"])
        agents, tracks = _active(rows, run, start, at, now, seats) if live else ([], 0)
        extra = {}
        if maintenance:
            extra.update(maintenance=True, stopped=stopped is not None)
        if pool.get("bundle"):
            raw = data["queue"]
            queue = {k: integer(raw[k]) for k in (
                "published", "ready", "busy", "reviewing", "dead", "retries",
                "remaining", "batches", "review_slots")}
            if (not _time(raw["producer_at"]) or raw["producer_at"] != at
                    or queue["published"] + queue["remaining"] != data["tasks"]
                    or queue["ready"] != data["pending"]
                    or not len(agents) <= queue["busy"] <= seats
                    or queue["review_slots"] != REVIEW_SLOTS[seats]
                    or integer(pool.get("review_slots", queue["review_slots"])) != queue["review_slots"]):
                return None, []
            extra["seats"] = seats
            extra["queue"] = dict(queue, producer_at=at)
        elif seats != LEGACY_SEATS or "queue" in data:
            return None, []
        return dict(
            **extra,
            live=live, at=at, tasks=data["tasks"], active=len(agents), queued=data["pending"],
            delivered=data["found"] + data["exhausted"], refilled=data["refilled"],
            checked=data["checked"], peak=data["peak"], expires=expires, failed=data["failed"],
            tracks=tracks, sources=data["sources"], found=data["found"], exhausted=data["exhausted"],
            drained=data["drained"],
        ), agents
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return None, []


def sessions(root, now):
    """Return current cloud subagents. Finished work only appears in the counters."""
    return _read(root, now)[1]


def summary(root, now):
    """Keep historical counters without carrying active seats past the lease or last progress."""
    return _read(root, now)[0]
