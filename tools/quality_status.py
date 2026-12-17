"""Project actual VM receipt intervals. A queued audit has no interval."""

import json
from collections import Counter
from functools import lru_cache

from tools.office_quality import ISSUES, POSTS, ident

FIRST = {ident("shift16-" + title) for title, _ in ISSUES}


def measure(sessions, started, at):
    """Return counts only. The caller validates the lease and heartbeat."""
    events, seen, first_ends, later = [], set(), [], []
    submitted = failed = 0
    if type(started) not in (int, float) or type(at) not in (int, float) or not 0 <= started <= at:
        return None
    for row in sessions:
        if not isinstance(row, dict) or row.get("department") != "验证审计部":
            continue
        parts = str(row.get("id")).split("/")
        if len(parts) != 3 or parts[0] != "resident" or parts[2] not in POSTS:
            continue
        _, key, owner = parts
        suffix = key.removeprefix("next-qc-")
        if (
            key in seen
            or key == suffix
            or len(suffix) != 16
            or set(suffix) - set("0123456789abcdef")
        ):
            continue
        start, end, state = row.get("start"), row.get("end"), row.get("state")
        if type(start) not in (float, int) or not started <= start <= at:
            continue
        if state == "running" and end is None and at - start <= 1235:
            pass
        elif (
            state in ("done", "failed", "interrupted")
            and type(end) in (float, int)
            and start < end <= at
        ):
            submitted += state == "done"
            failed += state != "done"
            if key in FIRST:
                first_ends.append(end)
            events.append((end, -1, owner))
        else:
            continue
        events.append((start, 1, owner))
        if key not in FIRST:
            later.append(start)
        seen.add(key)
    if not seen:
        return None
    # End events come before starts for the same timestamp. A seat counts once.
    busy = Counter()
    peak = 0
    for _, delta, owner in sorted(events):
        busy[owner] += delta
        peak = max(peak, sum(v > 0 for v in busy.values()))
    first_end = min(first_ends, default=at + 1)
    refills = [t for t in later if t >= first_end]
    return {
        "peak": peak,
        "started": len(seen),
        "submitted": submitted,
        "failed": failed,
        "refilled": len(refills),
        "last": max(refills, default=None),
    }


@lru_cache(maxsize=2)
def _closed(path, revision, started, stopped, count):
    archive = json.loads(path.read_bytes())
    rows = archive["sessions"]
    if (
        archive["at"] != stopped
        or len(rows) != count
        or len({r["id"] for r in rows}) != count
        or any(r["state"] == "running" or r["end"] is None for r in rows)
    ):
        return None
    history = measure(rows, started, stopped)
    if history and history["started"] == history["submitted"] + history["failed"]:
        return dict(history, closed=stopped)


def retired(now):
    """History is only available from the exact archive bound to the stop receipt."""
    import cloud_office
    from tools.night_report import qwen_retired

    try:
        folder, _, job = cloud_office.lease()
        stopped = qwen_retired(folder, job, now)
        if not stopped:
            return None
        marker = json.loads((folder / "retired-qwen.json").read_bytes())
        path = folder / "archive.json"
        if path.is_symlink() or not path.is_file() or marker["at"] != stopped:
            return None
        st = path.stat()
        return _closed(
            path,
            (st.st_ino, st.st_mtime_ns, st.st_size),
            job["started"],
            stopped,
            marker["receipts"],
        )
    except (OSError, AttributeError, KeyError, ValueError, TypeError, IndexError):
        return None


@lru_cache(maxsize=2)
def _verified(key, root, stamp):
    from tools.quality_follow import verify

    return verify(key, root, stamp)


def followup(now):
    """Keep API traffic separate from virtual employee and cloud VM activity."""
    import sqlite3

    from tools import quality_follow as queue

    try:
        batch = queue.pro_status.read(now)
        if not batch:
            return None
        key = queue.funding.read(queue.shift.LAB / queue.pro_review.POINTER)
        folder, grant = queue.funding.load(queue.shift.LAB / "funding", key)
        marker = folder / queue.STATE
        if marker.is_symlink() or not marker.is_file():
            return batch
        data = queue.funding.read(marker)
        stamp = data["at"]
        if (
            data["key"] != key
            or not grant["start"] <= stamp <= min(now + 5, grant["expires"])
            or not set(data["events"]) <= {"api-latency", "backup-delay"}
        ):
            return batch
        root = folder / "trial"
        # A single clock per immutable set of receipts, independent of polling.
        when = min((row["at"] for row in data["events"].values()), default=stamp)
        summary = _verified(key, root, when)
        if summary != data["verified"]:
            return batch
        done = 0
        with queue.review_integrity._ledger(root) as db:
            for row in data["events"].values():
                if (
                    row["state"] == "done"
                    and db.execute(
                        "SELECT 1 FROM model_calls WHERE id=? AND cost BETWEEN 0 AND bound "
                        "AND breach=0 AND result IS NOT NULL AND settled BETWEEN ? AND ?",
                        (row["id"], row["at"], now + 5),
                    ).fetchone()
                ):
                    done += 1
        return dict(
            batch,
            auto_done=done,
            checked=stamp,
            overlap=summary["all_active_overlap_s"],
            operations=summary["distinct_operations"],
            halted=bool(data.get("halted")),
        )
    except queue.review_integrity.ERRORS + (sqlite3.Error,):
        return None
