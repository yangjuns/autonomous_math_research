"""Read-only, per-question counts from the current signed draft and audit queue."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from copy import deepcopy
from math import isfinite
from threading import Lock

from lab import shift
from tools import separation as grant, separation_status as status, study_receipts


PUBLIC = frozenset(("unary-avoidance", "boolean-lower", "mask-selection", "proof-barriers"))
BUCKET = {
    ("unsent", "unsent"): "ready",
    ("inflight", "unsent"): "draft_active",
    ("success", "unsent"): "audit_ready",
    ("success", "inflight"): "audit_active",
    ("success", "deferred"): "intermediate",
    ("success", "success"): "done",
    ("failed", "unsent"): "failed",
    ("success", "failed"): "failed",
    ("success", "inadmissible"): "failed",
    ("held", "unsent"): "held",
    ("success", "held"): "held",
    ("rejected", "unsent"): "rejected",
    ("success", "rejected"): "rejected",
    ("skipped", "unsent"): "skipped",
}
FIELDS = (*dict.fromkeys(BUCKET.values()), "concluded", "cut_short", "blocked")
TERMINAL = ("done", "intermediate", "concluded", "cut_short", "failed", "rejected", "skipped")
TTL = 1.5
MAX_AGE = 6
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="study-queue-read")
_lock = Lock()
_cache = None


def _group(lanes, buckets, *, rows=None):
    """Only accept omitted suffixes already authenticated by the signed report."""
    groups = {}
    streak = {}
    for index, (name, bucket) in enumerate(zip(lanes, buckets, strict=True)):
        group = groups.setdefault(name, [])
        suffix = bool(group) and group[-1] in ("rejected", "concluded", "cut_short", "skipped")
        # _report checks draft_failure_limit against the frozen plan. A failed
        # audit or a pair of failures without a signed skip cannot create a gap.
        limited = bucket == "skipped" and streak.get(name) == 2
        status._require((bucket == "skipped") == (suffix or limited))
        if rows is not None:
            failed = bucket == "failed" and rows[index]["draft_state"] == "failed"
            streak[name] = streak.get(name, 0) + 1 if failed else 0
        if bucket in ("rejected", "concluded", "cut_short"):
            status._require(all(b in ("done", "failed", "intermediate") for b in group))
        group.append(bucket)
    # An ordinary last audit has no omitted suffix. It remains done or failed.
    status._require(all(g[-1] not in ("intermediate", "concluded", "cut_short")
                        for g in groups.values()))
    return groups


def _counts(lanes, buckets, workers, state, now, *, rows=None):
    groups = {name: {k: group.count(k) for k in FIELDS}
              for name, group in _group(lanes, buckets, rows=rows).items()}
    counts = {k: sum(group[k] for group in groups.values()) for k in FIELDS}
    full = workers is not None and counts["draft_active"] + counts["audit_active"] == workers

    def describe(row):
        total = sum(row.values())
        active = row["draft_active"] + row["audit_active"]
        if not total:
            mode = "empty"
        elif sum(row[k] for k in TERMINAL) == total:
            mode = "done"
        elif state in ("pending", "stopped"):
            mode = state
        elif full:
            mode = "full"
        elif active:
            mode = "active"
        else:
            mode = "ready" if row["ready"] or row["audit_ready"] else "stopped"
        return dict(row, total=total, active=active, state=mode)

    # Never return a free-form label, an operation ID, or a question or answer.
    visible = [dict(describe(row), index=i, key=name if name in PUBLIC else None)
               for i, (name, row) in enumerate(groups.items(), 1)]
    return dict(describe(counts), at=now, workers=workers, lanes=visible)


def _classify(questions, rows, report):
    status._require(report["independent"] is True and report["total"] == len(questions)
                    and all(type(report[k]) is int and report[k] >= 0 for k in
                            ("total", "workers", "active", "drafts", "reviews", "failed", "inadmissible", "held"))
                    and report["state"] in ("ready", "active", "stopped", "done")
                    and report["active"] <= report["workers"])
    marks, invalid = study_receipts._indices(report)
    study_receipts._check_marks(rows, marks, invalid)
    buckets = []
    for i, (question, row) in enumerate(zip(questions, rows, strict=True), 1):
        status._require(type(row["index"]) is int and row["index"] == i and row["question"] == question)
        bucket = BUCKET.get((row["draft_state"], row["audit_state"]))
        status._require(bucket is not None)
        buckets.append(marks.get(i, bucket))
    rejected = report.get("rejected", 0)
    status._require(type(rejected) is int and buckets.count("rejected") == rejected
                    and buckets.count("done") + buckets.count("concluded") == report["reviews"]
                    and buckets.count("failed") + buckets.count("cut_short")
                    == report["failed"] + report["inadmissible"]
                    and sum(r["audit_state"] == "inadmissible" for r in rows) == report["inadmissible"]
                    and buckets.count("held") == report["held"]
                    and buckets.count("draft_active") == report["stages"]["draft"]
                    and buckets.count("audit_active") == report["stages"]["audit"]
                    and sum(report["stages"].values()) == report["active"]
                    and sum(r["draft_state"] == "success" for r in rows) == report["drafts"])
    return buckets


def _verified(study, pointer, key, now):
    """Check the live pointer on both sides of the receipt reader's stable cut."""
    try:
        _, plan, _ = status._approval(pointer, key, now)
        report, rows = study_receipts.load_study(now=now)
        status._require(report and report["state"] != "unknown"
                        and grant.agenda.CURRENT is study and status._pointer() == pointer
                        and status._read(pointer) == key and plan["questions"] == list(study.questions)
                        and plan["lanes"] == list(study.lanes))
        buckets = _classify(study.questions, rows, report)
        state = report["state"]
        # The ledger can still be read after a review change or a controller
        # update. Such a grant cannot admit new drafts or audits.
        if "ready" in buckets or "audit_ready" in buckets:
            if state != "stopped":
                try:
                    if plan != grant.plan(plan["start"], plan["expires"]):
                        state = "stopped"
                except status.analysis_status.ERRORS:
                    state = "stopped"
            if state == "stopped":
                buckets = ["blocked" if b in ("ready", "audit_ready") else b for b in buckets]
        return _counts(study.lanes, buckets, report["workers"], state, now, rows=rows)
    except status.analysis_status.ERRORS:
        return dict(state="unknown", at=now)


def read(now):
    """Return sanitized counts. At most one local receipt scan can be in progress."""
    global _cache
    if type(now) not in (int, float) or not 0 < now < 253402300800 or not isfinite(now):
        return dict(state="unknown", at=None)
    try:
        study = grant.agenda.CURRENT
        lanes = getattr(study, "lanes", ())
        if not study.questions:
            return _counts((), (), None, "empty", now)
        if lanes == ():
            return dict(state="disabled", at=now)
        status._require(type(lanes) is tuple and len(lanes) == len(study.questions)
                        and all(type(s) is str and s.strip() for s in lanes)
                        and study.pointer == grant.POINTER and study.questions == grant.TOPICS)
        pointer = shift.LAB / study.pointer
        try:
            pointer.lstat()
        except FileNotFoundError:
            # A missing pointer after an earlier launch is not a pending batch.
            status._require(not any((shift.LAB / "funding").glob("*/" + grant.LOCK)))
            return _counts(lanes, ["blocked"] * len(lanes), None, "pending", now)
        status._require(status._pointer() == pointer)
        key = status._read(pointer)
        status._require(grant.api.ID.fullmatch(key))
        identity = (id(study), pointer, key)
        with _lock:
            if not _cache or _cache[0] != identity or not 0 <= now - _cache[1] < TTL:
                # Never queue work behind a busy verifier or serve an old batch.
                status._require(not _cache or _cache[2].done())
                previous = None
                if _cache and _cache[0] == identity and 0 <= now - _cache[1] < MAX_AGE:
                    previous = _cache[2].result()
                _cache = identity, now, _pool.submit(_verified, study, pointer, key, now), previous
            _, _, future, previous = _cache
        # Give cold reads one SQLite busy timeout. Refreshes with a recent
        # snapshot never wait for slow disk reads on the dashboard thread.
        try:
            result = future.result(timeout=0 if previous else 0.2)
        except TimeoutError:
            # Keep the original check time. Only an unfinished refresh can
            # reuse a known snapshot, never a completed verification failure.
            status._require(previous and 0 <= now - previous["at"] < MAX_AGE)
            result = previous
        status._require(grant.agenda.CURRENT is study and status._read(pointer) == key
                        and status._pointer() == pointer)
        return deepcopy(result)
    except status.analysis_status.ERRORS:
        return dict(state="unknown", at=now)
