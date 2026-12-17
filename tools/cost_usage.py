"""Cache backup usage and VM operation times. No bucket objects or keys."""
from datetime import datetime, timezone
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import cloud_trial
import institute_costs

CONFIG = Path.home() / ".config/math-research/backup.json"
LAB = Path(__file__).resolve().parents[1] / ".lab"
INTERVAL = 1800
VM_NAME = re.compile(r"(?:math-(?:office|trial|verify)|analysis-(?:lean|queue))-[a-z0-9-]*[a-z0-9]")
_running = threading.Lock()


def _project(lab):
    settings = json.loads(CONFIG.read_bytes())
    project = settings["project"]
    if (not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project)
            or Path(settings["source"]).resolve() != lab.resolve()
            or settings["remote"] != f"gs:math-research-{project}:/restic"):
        raise ValueError("backup configuration mismatch")
    return project


def _gcloud(*args):
    cli = Path.home() / "google-cloud-sdk/bin/gcloud"
    return subprocess.run([str(cli) if cli.is_file() else "gcloud", *args, "--quiet"],
                          capture_output=True, text=True, check=True, timeout=30).stdout.strip()


def _save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as f:
        temp = Path(f.name)
        try:
            json.dump(data, f, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def _ordered_times(record):
    if not isinstance(record, dict):
        return False
    values = [record[k] for k in ("started", "ip_removed", "deleted") if k in record]
    return (all(type(t) in (int, float) and 0 <= t < float("inf") for t in values)
            and values == sorted(values))


def _merge_times(previous, events):
    """Accept one consistent history per instance, independent of row order."""
    updates = {}
    power = {"stops": set(), "starts": set()}
    for field, raw in events:
        if not isinstance(raw, str):
            raise ValueError("missing operation time")
        when = datetime.fromisoformat(raw)
        if when.utcoffset() is None:
            raise ValueError("ambiguous operation time")
        stamp = when.timestamp()
        if field in power:
            if stamp < 0:
                raise ValueError("invalid power operation time")
            power[field].add(stamp)
            continue
        if updates.setdefault(field, stamp) != stamp:
            raise ValueError("conflicting operation times")
    if _ordered_times(previous):
        if any(previous.get(k, v) != v for k, v in updates.items()):
            raise ValueError("operation conflicts with cached receipt")
        updates = previous | updates
    elif not {"started", "deleted"} <= updates.keys():
        # Never combine an invalid cached history with a partial response.
        raise ValueError("incomplete replacement history")
    if not _ordered_times(updates):
        raise ValueError("out-of-order operation times")
    # A later list can fill a missing stop or start. Save partial histories
    # without inferring any outage until the complete sequence alternates.
    for field, stamps in power.items():
        if not stamps:
            continue
        prior = updates.get(field, [])
        if not isinstance(prior, list) or any(not institute_costs._number(t) for t in prior):
            raise ValueError("invalid cached power events")
        # Replaying a known stop cannot repair an unreadable start.
        if stamps.difference(prior):
            updates.pop("power_conflict", None)
        updates[field] = sorted(stamps.union(prior))
    return updates


def _pending_instances(lab, project, times):
    """Bind each still incomplete operation history to its approved plan."""
    root = lab / "cloud-trial"
    targets = {}
    denials = {}
    for receipt in root.glob("*/job.json"):
        job = cloud_trial.read(receipt)
        if not isinstance(job, dict):
            continue
        key = str(job.get("instance_id"))
        prior = times.get(key, {})
        if job.get("decision") != "approved" or job.get("key") != receipt.parent.name:
            continue
        rejected = institute_costs.quota_key(job)
        if rejected:
            if institute_costs.confirmed_denial(job, times):
                continue
        elif not re.fullmatch(r"[1-9][0-9]*", key):
            continue
        elif _ordered_times(prior) and {"started", "deleted"} <= prior.keys():
            # The local shutdown receipt can precede a delayed provider stop
            # even when a deletion is already visible. Ordinary closed trials
            # need no further lookup for an optional IP removal timestamp.
            missing_stop = not prior.get("stops") and receipt.with_name("cpu-stopped.json").is_file()
            if not missing_stop and institute_costs._power_events(
                    prior, prior["started"], prior["deleted"]) is not None:
                continue
        try:
            _, plan = cloud_trial._load(root, job["key"])
        except (OSError, ValueError):
            logging.warning("Skipping unverified VM plan during operation lookup")
            continue
        if not isinstance(plan, dict):
            continue
        name = plan.get("name")
        if (plan.get("project") != project or plan.get("zone") != cloud_trial.ZONE
                or not isinstance(name, str) or not VM_NAME.fullmatch(name)):
            continue
        if rejected:
            denials[rejected] = (name, job)
        elif targets.setdefault(key, name) != name:
            raise ValueError("conflicting VM operation targets")
    return targets, denials


def _rejection(operations, suffix):
    # No instance ID in the job. Do not infer a match after a name was reused.
    matches = [op for op in operations if str(op.get("targetLink")).endswith(suffix)]
    if len(matches) != 1:
        return None
    op = matches[0]
    try:
        errors = op["error"]["errors"]
        if (op["operationType"] != "insert" or op["status"] != "DONE"
                or not isinstance(errors, list) or len(errors) != 1
                or errors[0]["code"] != "QUOTA_EXCEEDED"
                or not re.search(r"\bCPUS_ALL_REGIONS\b", errors[0]["message"])):
            return None
        start, end = (datetime.fromisoformat(op[k]) for k in ("insertTime", "endTime"))
        if start.utcoffset() is None or end.utcoffset() is None:
            return None
        return dict(target_id=str(op["targetId"]), inserted=start.timestamp(),
                    rejected=end.timestamp(), code="QUOTA_EXCEEDED", quota="CPUS_ALL_REGIONS")
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def _instances(lab, project):
    path = lab / "costs/instances.json"
    times = json.loads(path.read_bytes()) if path.exists() else {}
    targets, denials = _pending_instances(lab, project, times)
    if not targets and not denials:
        return
    # Ask for exact names only. An instance name can be reused, so also
    # require the immutable target ID and project/zone path in each result.
    prefix = f"/projects/{project}/zones/{cloud_trial.ZONE}/instances/"
    names = "|".join(sorted(set(targets.values()) | {name for name, _ in denials.values()}))
    operations = json.loads(_gcloud(
        "compute", "operations", "list", "--project=" + project,
        f"--filter=targetLink~'{prefix}({names})$'",
        "--format=json(targetId,targetLink,operationType,insertTime,endTime,status,error)"))
    fields = {"insert": "started", "delete": "deleted", "deleteAccessConfig": "ip_removed",
              "stop": "stops", "start": "starts"}
    events = {}
    for row in operations:
        key = str(row.get("targetId"))
        field = fields.get(row.get("operationType"))
        if (key in targets and field and row.get("status") == "DONE" and not row.get("error")
                and str(row.get("targetLink")).endswith(prefix + targets[key])):
            events.setdefault(key, []).append((field, row.get("endTime")))
    changed = False
    for key, rows in events.items():
        previous = times.get(key, {})
        try:
            record = _merge_times(previous, rows)
        except (ValueError, OverflowError, OSError):
            logging.warning("Ignoring inconsistent VM operation history, retaining prior record")
            if not isinstance(previous, dict) or not any(field in ("stops", "starts") for field, _ in rows):
                continue
            # In particular, do not keep discounting an old stop if a new
            # start is present but the time cannot be trusted.
            record = dict(previous, power_conflict=True)
        if record != previous:
            times[key] = record
            changed = True
    for key, (name, job) in denials.items():
        record = _rejection(operations, prefix + name)
        if (record and record["target_id"] not in targets
                and institute_costs.confirmed_denial(job, times | {key: record})):
            times[key] = record
            changed = True
    if changed:
        _save(path, times)


def _points(project, token, metric, created, cutoff):
    url = f"https://monitoring.googleapis.com/v3/projects/{project}/timeSeries?"
    params = {
        "filter": (f'metric.type="storage.googleapis.com/{metric}" AND resource.type="gcs_bucket" '
                   f'AND resource.labels.bucket_name="math-research-{project}"'),
        "interval.startTime": created.isoformat(),
        "interval.endTime": cutoff.isoformat(),
        "aggregation.alignmentPeriod": "3600s",
        "aggregation.perSeriesAligner": "ALIGN_SUM",
    }
    while True:
        request = Request(url + urlencode(params))
        request.add_unredirected_header("Authorization", "Bearer " + token)
        with urlopen(request, timeout=20) as response:
            data = json.load(response)
        if data.get("executionErrors") or data.get("unreachable"):
            raise ValueError("partial usage response")
        if not data.get("timeSeries"):
            raise ValueError("empty usage response")
        for series in data["timeSeries"]:
            labels = series["metric"]["labels"]
            if labels["response_code"] == "OK":
                for point in series["points"]:
                    yield (labels["method"], int(point["value"]["int64Value"]),
                           datetime.fromisoformat(point["interval"]["endTime"]))
        if not data.get("nextPageToken"):
            return
        params["pageToken"] = data["nextPageToken"]


def _collect(project):
    region, tier, since, *hierarchical = _gcloud(
        "storage", "buckets", "describe", f"gs://math-research-{project}", "--raw",
        "--format=value(location,storageClass,timeCreated,hierarchicalNamespace.enabled)").split()
    if ((region, tier) != ("US", "STANDARD")
            or [v.lower() for v in hierarchical] not in ([], ["false"])):
        raise ValueError("unsupported bucket pricing")
    created = datetime.fromisoformat(since)
    cutoff = datetime.now(timezone.utc)
    token = _gcloud("auth", "print-access-token")

    def points(metric):
        return _points(project, token, metric, created, cutoff)

    a = b = written = 0
    # Retain just the two download paths whose sizes we can compare. They
    # are already included in the cumulative class/byte totals below.
    methods = dict(lists=0, reads=0, list_bytes=0, read_bytes=0)
    gib_hours = 0.0
    for method, count, _ in points("api/request_count"):
        if method == "ListObjects":
            methods["lists"] += count
        elif method == "ReadObject":
            methods["reads"] += count
        if method in {"ListObjects", "WriteObject", "SetIamPolicy"}:
            a += count
        elif method in {"ReadObject", "GetObjectMetadata", "GetBucketMetadata", "GetIamPolicy"}:
            b += count
    sent = 0
    for method, size, _ in points("network/sent_bytes_count"):
        sent += size
        if method == "ListObjects":
            methods["list_bytes"] += size
        elif method == "ReadObject":
            methods["read_bytes"] += size
    for method, size, end in points("network/received_bytes_count"):
        if method == "WriteObject":
            written += size
            # Approximate each upload by the middle of its hour. No deduction
            # for objects later purged from the soft-delete retention window.
            hours = ((cutoff - end).total_seconds() + min((end - created).total_seconds(), 3600) / 2) / 3600
            gib_hours += size / 2**30 * hours
    return dict(at=cutoff.timestamp(), class_a=a, class_b=b, sent_bytes=sent, methods=methods,
                written_bytes=written, gib_hours=gib_hours)


def _method_changes(previous, current):
    """A missing baseline or a late revision must never look like savings."""
    old, new = previous.get("methods"), current.get("methods")
    if not isinstance(old, dict) or not isinstance(new, dict) or previous["at"] >= current["at"]:
        return None
    delta = {}
    for key in ("reads", "lists", "read_bytes", "list_bytes"):
        if (type(old.get(key)) is not int or type(new.get(key)) is not int
                or not 0 <= old[key] <= new[key]):
            return None
        delta[key] = new[key] - old[key]
    if (delta["lists"] > current["class_a"] - previous["class_a"]
            or delta["reads"] > current["class_b"] - previous["class_b"]
            or delta["list_bytes"] + delta["read_bytes"] > current["sent_bytes"] - previous["sent_bytes"]):
        return None
    return dict(start=previous["at"], end=current["at"], **delta)


def refresh(lab, *, automatic=False):
    """Replace the entire series total so delayed points are counted just once."""
    path = lab / "costs/usage.json"
    if automatic and not path.is_file():
        return
    project = _project(lab)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = json.loads(path.read_bytes()) if path.exists() else {}
        if automatic and time.time() - previous.get("at", 0) < INTERVAL:
            return previous
        try:
            _instances(lab, project)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            logging.warning("VM operation times unavailable, using existing records")
        result = _collect(project)
        if any(result[key] < previous.get(key, 0) for key in
               ("at", "class_a", "class_b", "sent_bytes", "written_bytes")):
            raise ValueError("incomplete cumulative usage")
        change = _method_changes(previous, result)
        if change is not None:
            result["method_changes"] = change
        _save(path, result)
        return result
    finally:
        os.close(fd)


def start(lab):
    """Only a manually seeded cache enables the monitor's half-hour refresh."""
    path = lab / "costs/usage.json"
    if not path.is_file() or not _running.acquire(blocking=False):
        return

    def run():
        try:
            while path.is_file():
                delay = INTERVAL
                try:
                    current = refresh(lab, automatic=True)
                    if current:
                        delay = max(1, min(INTERVAL, current["at"] + INTERVAL - time.time()))
                except Exception:
                    logging.warning("Backup usage refresh deferred, keeping previous totals")
                time.sleep(delay)
        finally:
            _running.release()

    threading.Thread(target=run, name="backup-usage", daemon=True).start()


if __name__ == "__main__":
    print(json.dumps(refresh(LAB)))
