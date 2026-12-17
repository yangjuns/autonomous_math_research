"""Read-only local counters, cloud recovery receipts and estimated backup costs."""
import json
import math
from statistics import median
import subprocess

from institute_costs import BACKUP_NUSD, backup_cost


WINDOW = 3600
LIMIT = 180
PREFIX = "sync_timing "
STATES = ("completed", "idle", "deferred", "failed", "unknown", "invalid")
PHASES = ("list_local", "list_remote", "copy", "restore_remote", "verify_remote",
          "local_recheck", "wait_local")


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _classify(row, finished):
    for key in ("pending", "completed", "remote_lists"):
        if key in row and (type(row[key]) is not int or row[key] < 0):
            return "invalid"
    for key in ("copy_first", "reused_local", "isolated_cache", "ok", "joined_capture"):
        if key in row and type(row[key]) is not bool:
            return "invalid"
    if any(not _number(row[k]) for k in (*PHASES, "total") if k in row):
        return "invalid"
    # Failure before listing the queue can omit pending. Older sync() versions
    # also emitted timings from finally on exceptions without recording ok.
    if "ok" not in row:
        return "unknown"
    if not row["ok"]:
        return "failed"
    done, pending = row.get("completed"), row.get("pending")
    if (done is None or pending is None or done > pending or not row.get("total")
            or row["total"] > finished or row.get("copy_first") and not row.get("copy")
            or any(row.get(k, 0) > row["total"] for k in PHASES)):
        return "invalid"
    if done and (not row.get("restore_remote") or not row.get("verify_remote")
                 or row.get("remote_lists") == 0):
        return "invalid"
    if done < pending:
        return "deferred"
    return "completed" if done else "idle"


def _aggregate(lines, now):
    counts = dict.fromkeys((*STATES, "generations", "normal", "local_recheck", "joined_capture"), 0)
    seen, totals = set(), []
    paths = {key: [] for key in ("reused", "joined", "rechecked")}
    for line in lines[:LIMIT]:
        try:
            entry = json.loads(line)
            message = entry["MESSAGE"]
            if not isinstance(message, str):
                raise ValueError
            if not message.startswith(PREFIX):
                continue
            # The service writes this line in sync()'s finally block.
            stamp = entry["__REALTIME_TIMESTAMP"]
            if not isinstance(stamp, str) or not stamp.isdecimal():
                raise ValueError
            finished = int(stamp) / 1_000_000
            if not now - WINDOW < finished <= now:
                continue
            key = entry.get("__CURSOR", stamp)
            if not isinstance(key, str) or not key:
                raise ValueError
            if key in seen:
                continue
            seen.add(key)
            row = json.loads(message[len(PREFIX):])
            status = _classify(row, finished) if isinstance(row, dict) else "invalid"
        except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
            status = "invalid"
        counts[status] += 1
        if status == "invalid":
            continue
        counts["local_recheck"] += int(row.get("local_recheck", 0) > 0)
        if status in ("deferred", "completed"):
            counts["generations"] += row["completed"]
        if status == "completed" and row.get("joined_capture") and row.get("reused_local"):
            counts["joined_capture"] += 1
        # Keep the slow paths visible even if the mix of arrivals changes.
        # Exclude repair, interrupted restores and multi-generation passes.
        if (status == "completed" and row["completed"] == 1 and row.get("copy", 0) > 0
                and row.get("isolated_cache") and row.get("remote_lists", 0) > 0):
            if row.get("joined_capture") and row.get("reused_local"):
                paths["joined"].append(row["total"])
            elif row.get("reused_local") and not row.get("local_recheck"):
                paths["reused"].append(row["total"])
            elif row.get("local_recheck") and not row.get("reused_local"):
                paths["rechecked"].append(row["total"])
        if (status == "completed" and row["completed"] == 1 and row.get("copy", 0) > 0
                and all(row.get(k) is True for k in ("copy_first", "reused_local", "isolated_cache"))):
            counts["normal"] += 1
            if row.get("remote_lists") == 1:
                totals.append(row["total"])
    samples = sum(counts[k] for k in STATES)
    partial = counts["unknown"] or counts["invalid"] or len(lines) >= LIMIT
    durations = {key: dict(count=len(times), median_seconds=round(median(times), 4),
                           max_seconds=max(times)) for key, times in paths.items() if times}
    return dict(state="partial" if partial else "ok" if samples else "empty", samples=samples,
                limited=len(lines) >= LIMIT, single_list=len(totals), durations=durations,
                median_total=round(median(totals), 4) if totals else None, **counts)


def summary(now):
    """Window by completion. State describes journal coverage, not backup health.

    Counts are sync passes except for generations saved in completed or deferred
    passes. The median is seconds for normal single-generation, one-list passes.
    """
    report = dict(at=now, window_seconds=WINDOW)
    command = ["journalctl", "--user", "-u", "math-research-sync.service", "--no-pager",
               "--output=json", "--output-fields=MESSAGE", "--grep=^" + PREFIX,
               f"--since=@{math.floor(now - WINDOW)}", f"--until=@{math.ceil(now)}", f"--lines={LIMIT}"]
    try:
        result = subprocess.run(command, capture_output=True, timeout=2, check=False)
    except (OSError, subprocess.SubprocessError):
        return dict(report, state="unavailable")
    # journalctl --grep exits 1 with no diagnostics if nothing matched.
    if result.returncode and not (result.returncode == 1 and not result.stdout and not result.stderr):
        return dict(report, state="unavailable")
    return dict(report, **_aggregate(result.stdout.splitlines(), now))


def coverage(state, now):
    """Report age before a newer verified generation, without revealing its ID.

    Confirmations can replay older generations. Only advances count. A later
    rescan can overwrite the previous coverage time, so don't reconstruct
    an interval through that ambiguous point.
    """
    from backup import HASH, covered_at
    try:
        records = json.loads((state / "confirmed.json").read_bytes())
        if not isinstance(records, dict) or not records:
            return dict(state="unavailable")
        times = []
        for key, row in records.items():
            captured, verified, covered = row["captured"], row["verified"], covered_at(row)
            if (key != row["digest"] or not HASH.fullmatch(key) or not HASH.fullmatch(row["id"])
                    or not all(_number(t) for t in (captured, verified, covered))
                    or not 0 < captured <= verified <= now or not captured <= covered <= now):
                return dict(state="unavailable")
            times.append((verified, covered))
    except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        return dict(state="unavailable")
    best = 0
    gaps = []
    unknown = 0
    for verified, covered in sorted(times):
        if verified > now - WINDOW:
            if not best or best > verified:
                unknown += 1
            elif covered > best:
                gaps.append(verified - best)
        best = max(best, covered)
    return dict(state="partial" if unknown else "ok", age_seconds=int(now - best),
                intervals=len(gaps), unknown=unknown, at_least_5m=sum(gap >= 300 for gap in gaps),
                max_age_seconds=round(max(gaps), 3) if gaps else None)


def usage(lab, now, prior):
    """Compare consecutive provider samples, never the overlapping patrol windows."""
    total, at, items = backup_cost(lab, now)
    if total is None:
        return dict(state="unavailable")
    current = dict(at=at, **items)
    result = dict(state="stale" if now - at > WINDOW else "ok", current=current,
                  rates_nusd=BACKUP_NUSD.copy(), estimated_nusd=total, delta_nusd=None)
    # Price corrections are not usage changes, even when rising consumption
    # would hide the correction in a higher cumulative bill.
    if not isinstance(prior, dict) or prior.get("rates_nusd") != BACKUP_NUSD:
        return result
    last = prior.get("current")
    if last == current:
        last = prior.get("previous")
    if not isinstance(last, dict):
        return result
    if (not _number(last.get("at")) or not 0 < last["at"] < at
            or any(type(last.get(k)) is not int or not 0 <= last[k] <= v for k, v in items.items())):
        return dict(result, state="inconsistent")
    result["previous"] = {k: last[k] for k in current}
    result["delta_nusd"] = {k: v - last[k] for k, v in items.items()}
    return result
