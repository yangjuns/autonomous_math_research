"""Read-only cost estimates. All ledger amounts are integer nanodollars."""

import json
import math
from datetime import datetime
from zoneinfo import ZoneInfo


# On-demand US Central rates used by the approved plans in docs/CLOUD_TRIAL.md.
# Keep the original full-term quotes independent from the elapsed charges.
HOST_PER_HOUR = {
    "n2-custom-8-32768": 8 * 0.03319155 + 32 * 0.00444885,
    "n2-custom-2-2048": 2 * (0.03319155 + 0.00444885),
    "n2-custom-30-245760": 30 * 0.03319155 + 240 * 0.00444885,
    "n2-custom-64-131072": 64 * 0.03319155 + 128 * 0.00444885,
    "n2-highcpu-16": 0.573568,
    "n2-custom-14-14336": 14 * (0.03319155 + 0.00444885),
    "n2-custom-30-30720": 30 * (0.03319155 + 0.00444885),
}
DISK_PER_HOUR = 10 * 0.000054795
IP_PER_HOUR = 0.005
# US multi-region Standard, flat namespace. Operation prices are per request,
# transfer/replication per GiB and storage per GiB-hour, all in nanodollars.
BACKUP_NUSD = dict(class_a=10_000, class_b=400, transfer=120_000_000,
                   replication=20_000_000, storage=35_616)


def _read(path):
    try:
        data = json.loads(path.read_bytes())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _number(value):
    return type(value) in (int, float) and 0 <= value < math.inf


def instance_times(lab):
    # Instance IDs are numeric. Failed inserts use the separate quota namespace.
    times = _read(lab / "costs" / "instances.json")
    for marker in (lab / "cloud-trial").glob("*/cpu-stopped.json"):
        row, job = _read(marker), _read(marker.with_name("job.json"))
        instance, at = row.get("instance"), row.get("at")
        if (isinstance(instance, str) and instance.isascii() and instance.isdecimal()
                and instance == job.get("instance_id") and isinstance(times.get(instance, {}), dict)
                and job.get("key") == marker.parent.name and job.get("decision") == "approved"
                and _number(job.get("started")) and _number(at) and at >= job["started"]):
            times.setdefault(instance, {})["cpu_stopped"] = at
    return times


def quota_key(job):
    """Only an explicit, terminal CPU quota rejection can be reconciled."""
    if (job.get("decision") == "approved" and job.get("state") == "failed"
            and job.get("cleanup") == "not_created" and "instance_id" not in job
            and job.get("failure") == "CPUS_ALL_REGIONS"
            and isinstance(job.get("key"), str) and len(job["key"]) == 64
            and _number(job.get("started")) and _number(job.get("ended"))
            and 0 < job["started"] <= job["ended"]):
        return "quota:" + job["key"]


def confirmed_denial(job, times):
    """A failed operation can have a target ID even though no VM was created."""
    key = quota_key(job)
    row = times.get(key) if key else None
    if not isinstance(row, dict):
        return False
    target = row.get("target_id")
    return (isinstance(target, str) and target.isascii() and target.isdecimal()
            and not target.startswith("0") and target not in times
            and row.get("code") == "QUOTA_EXCEEDED" and row.get("quota") == job["failure"]
            and _number(row.get("inserted")) and _number(row.get("rejected"))
            and job["started"] <= row["inserted"] <= row["rejected"] <= job["ended"])


def _power_events(record, start, deleted):
    """Return alternating GCE stop/start completions, or None on incomplete evidence."""
    if record.get("power_conflict"):
        return None
    stops, starts = record.get("stops", []), record.get("starts", [])
    if not isinstance(stops, list) or not isinstance(starts, list):
        return None
    # An older controller recorded shutdown locally. A GCE stop, when
    # available, supersedes that marker rather than adding a second stop.
    if not stops and "cpu_stopped" in record:
        stops = [record["cpu_stopped"]]
    if any(not _number(t) or t < start or (deleted is not None and t > deleted)
           for t in (*stops, *starts)):
        return None
    events = sorted({(t, False) for t in stops} | {(t, True) for t in starts})
    for i, (at, running) in enumerate(events):
        if running != bool(i % 2) or (i and at == events[i-1][0]):
            return None
    return events


def _running_seconds(events, start, cutoff, ip_end):
    """Host has a one-minute minimum per launch. Ephemeral IP has no such floor."""
    host = ip = 0
    since = start
    for at, running in events:
        if at > cutoff:
            break
        if running:
            since = at
        else:
            host += max(60, at - since)
            ip += max(0, min(at, ip_end) - since)
            since = None
    if since is not None:
        host += max(60, cutoff - since)
        ip += max(0, min(cutoff, ip_end) - since)
    return host, ip


def vm_cost(plan, job, times, now):
    """Prefer provider times. A collected result alone does not end a lease."""
    instance = job.get("instance_id")
    rate = HOST_PER_HOUR.get(plan["machine"])
    # The caller verifies the plan hash and parent folder before pricing.
    if not instance and confirmed_denial(job, times) and job["ended"] <= now:
        return 0
    if not instance or rate is None or plan["zone"] != "us-central1-a":
        return None
    record = times.get(str(instance), {})
    if not isinstance(record, dict):
        return None
    start = record.get("started", job.get("started"))
    if not _number(start) or start > now:
        return None
    end = record.get("deleted")
    if end is None and job.get("cleanup") == "deleted":
        end = job.get("ended")
    if end is not None and (not _number(end) or end < start):
        return None
    events = _power_events(record, start, end)
    if end is None:
        # A stop cancels the original runtime deadline. Keep charging the
        # attached disk until deletion is observed, even past that deadline.
        if events is None or (events and events[0][0] <= now):
            end = now
        else:
            end = job.get("expires", start + plan["minutes"] * 60)
    if not _number(end) or end < start:
        return None
    stop = min(end, now)
    ip_end = record.get("ip_removed", stop)
    if not _number(ip_end) or ip_end < start:
        return None
    # Conflicting or incomplete transitions cannot justify a discount.
    host_seconds, ip_seconds = _running_seconds(events or [], start, stop, ip_end)
    if not plan.get("agents") or plan.get("queue_node"):
        ip_seconds = 0
    # Both compiler quotes include the 60 GiB balanced disk and IPv4.
    if ((plan.get("analysis_mathlib") or plan.get("frege_baseline") is True)
            and plan.get("minutes") and _number(plan.get("estimate_usd"))):
        return round(1e9 * plan["estimate_usd"] * (stop-start) / (60*plan["minutes"]))
    return round(1e9 * (rate * host_seconds + DISK_PER_HOUR * (stop - start)
                        + IP_PER_HOUR * ip_seconds) / 3600)


def backup_cost(lab, now):
    """US multi-region Standard, list rates before credits (docs/COSTS.md)."""
    usage = _read(lab / "costs" / "usage.json")
    if (not all(_number(usage.get(k)) for k in
                ("at", "class_a", "class_b", "sent_bytes", "written_bytes", "gib_hours"))
            or not 0 < usage["at"] <= now):
        return None, None, {}
    items = {
        "operations": sum(BACKUP_NUSD[k] * usage[k] for k in ("class_a", "class_b")),
        "transfer": round(BACKUP_NUSD["transfer"] * usage["sent_bytes"] / 2**30),
        "replication": round(BACKUP_NUSD["replication"] * usage["written_bytes"] / 2**30),
        "storage": round(BACKUP_NUSD["storage"] * usage["gib_hours"]),
    }
    return sum(items.values()), usage["at"], items


def summary(lab, api, batches, now):
    machines = [b.get("accrued") for b in batches if b["kind"] == "VM"]
    vm = sum(cost for cost in machines if cost is not None)
    backup, at, items = backup_cost(lab, now)
    result = dict(total=api + vm + (backup or 0), vm=vm, unpriced_vm=machines.count(None),
                  backup=backup, backup_at=at, backup_items=items)
    notes = []
    if result["unpriced_vm"]:
        notes.append(f'{result["unpriced_vm"]} 笔云机待核对，未计入')
    if at is None:
        notes.append("备份用量待核对，未计入")
    else:
        stamp = datetime.fromtimestamp(at, ZoneInfo("America/Los_Angeles"))
        notes.append(f'备份用量截至 {stamp:%m/%d %H:%M}（洛杉矶）')
        if now - at > 3600:
            notes.append("备份用量已超过 1 小时未更新")
    result["note"] = "。".join(notes) + "。"
    return result
