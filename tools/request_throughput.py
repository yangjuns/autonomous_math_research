"""Rolling, read-only separation grant metrics. A receipt is not a proof review."""
from math import fsum, isfinite
from pathlib import Path
from threading import Lock
import time

from lab.store import digest, encode
from tools import hypothesis_status, separation_status as status
from tools.capacity_review import terminal_count, valid_question_counts

WINDOW = 3600
TTL = 5
_closed = {}
_lock = Lock()


def _ready(pointer, plan, report, rows, remaining, occupied=0, pooled=False):
    if not (remaining and report["independent"] and report["state"] in ("active", "ready")):
        return 0
    # New signed plans pin the controller as well as the proof review.
    if "parallel" in plan and not plan.get("controller"):
        return 0
    if "controller" in plan:
        try:
            current = status.grant.plan(plan["start"], plan["expires"])
            if pointer.name == status.grant.POINTER:
                if plan != current:
                    return 0
            elif not pooled or not report["active"]:
                return 0
            else:
                # _approval has checked the old grant's own manifest, depth,
                # questions, prices and cap. Its worker must still match the
                # shared controller and proof review, even after a handoff.
                if any(plan[k] != current[k] for k in ("parallel", "controller", "proof_scope", "shift")):
                    return 0
        except status.analysis_status.ERRORS:
            return 0
    committed = sum(r["bound"] if r["cost"] is None else r["cost"] for r in rows.values())
    # Only drafts that actually need an audit reserve a handoff slot.
    slots = plan["workers"] - max(report["active"] + report["held"], occupied)
    return max(0, min(remaining, slots, plan["max_calls"] - len(rows),
                      (plan["cap"] - committed) // plan["bound"]))


def _awaiting_audit(root, question, draft, report):
    # Only recheck a missing audit when at least one was inadmissible. Such a
    # step is terminal and releases its independent fallback, just like a failure.
    if not report["inadmissible"]:
        return True
    answer = status._answer(root, draft)
    status._require(answer is not None)
    try:
        status.grant.protocol.body(question, answer)
    except ValueError:
        return False
    return True


def _project(pointer, key, now, root, plan, receipt, pooled, report=None):
    # The verifier checks the approval, frozen cohort, per-question inputs,
    # predecessor, leases, payment, response object and actual send telemetry.
    if report is None:
        report = status._report(pointer, key, now, cadence=True)
    status._require(valid_question_counts(report, signed_draft_limit=plan.get("draft_failure_limit") == 2)
                    and report["total"] == len(plan["questions"]))
    rows, _, _, _ = status._ledger(root, receipt)
    calls = {c["id"]: c for c in report["calls"]}
    status._require(len(calls) == len(report["calls"]) == len(rows))
    source = str(root.relative_to(status.shift.LAB))
    pairs, failures, spans = [], [], []
    chain = "parallel" in plan
    unsent, occupied, rejected = set(), set(), set()
    finished_lanes, skipped = set(), []
    draft_streak = {}
    early = set(report.get("concluded_indices", ()))
    cut = set(report.get("cut_short_indices", ()))
    intermediate = set(report.get("intermediate_indices", ()))
    inadmissible = set(report.get("inadmissible_indices", ()))
    # Counts alone cannot establish which lane ended or which draft needs
    # no audit. These steps must have a successor in the signed lane.
    status._require(len(early) == report.get("early_finished", 0)
                    and len(cut) == report.get("cut_short", 0)
                    and len(intermediate) == report.get("intermediate", 0)
                    and (not (early or cut) or "skipped_indices" in report))
    last = {lane: i for i, lane in enumerate(plan["lanes"], 1)} if chain else {}
    for index, question in enumerate(plan["questions"]):
        # Legacy directions rotate independent jobs. Only a signed pursuit
        # window makes later questions depend on the preceding step.
        lane = plan["lanes"][index] if chain else index
        number = index + 1
        if lane in rejected or lane in finished_lanes:
            # These steps have no call or launch eligibility. An unexpected
            # operation here will remain in calls and fail the check below.
            skipped.append(number)
            continue
        if number in early or number in cut or number in intermediate:
            status._require(chain and number < last[lane])
        draft = None
        for stage, label in status.STAGES.items():
            op = digest(encode([status.grant.GRANT, question, stage]))
            row = rows.get(op)
            if row is None:
                if stage == "draft":
                    unsent.add(lane)
                elif draft is not None and number in intermediate:
                    intermediate.remove(number)
                elif draft is not None and number in inadmissible:
                    inadmissible.remove(number)
                    if number in cut:
                        cut.remove(number)
                        finished_lanes.add(lane)
                elif (chain and report["state"] in ("ready", "active") and draft is not None
                      and ("inadmissible_indices" in report or _awaiting_audit(root, question, draft, report))):
                    occupied.add(lane)
                break
            call = calls.pop(digest(encode([source, op]))[:10])
            start, end, state = call["start"], call["end"], call["state"]
            status._require(call["stage"] == label and end == row["finished"]
                            and (state in ("success", "failed")) == (row["cost"] is not None))
            if state == "inflight" or (state == "held" and end is None and row["expiry"] is not None
                                       and now < min(row["expiry"], row["start"] + status.RATE.timeout, plan["expires"])):
                occupied.add(lane)
            if state == "inflight":
                # The verifier requires a fresh lease and a real send.
                spans.append((start, now))
            elif call["confirmed_span"]:
                # A later billing reconciliation must not extend the interval.
                spans.append((start, min(end, row["start"] + status.RATE.timeout, plan["expires"])))
                if state == "failed":
                    status.analysis_status._object(root, row["result"])
                    failures.append(row["settled"])
                    if stage == "draft" and plan.get("draft_failure_limit") == 2:
                        draft_streak[lane] = draft_streak.get(lane, 0) + 1
                        if draft_streak[lane] == 2:
                            finished_lanes.add(lane)
                    if number in cut and stage == "audit":
                        status._require(draft is not None)
                        cut.remove(number)
                        finished_lanes.add(lane)
                elif state == "rejected":
                    # The call occupied a slot until its confirmed end. It
                    # stays reserved in _ready, without a pair or paid failure.
                    rejected.add(lane)
                elif state == "success":
                    if stage == "draft":
                        draft_streak[lane] = 0
                        draft = row
                    else:
                        status._require(draft is not None)
                        pairs.append(end)
                        if number in early:
                            early.remove(number)
                            finished_lanes.add(lane)
            else:
                # A connecting reservation occupies a slot but supplies no span.
                # A paid row with only a fallback start cannot verify the hour.
                status._require(state == "held")
    status._require(not calls and not early and not cut and not intermediate and not inadmissible
                    and len(pairs) == report["reviews"] and len(failures) == report["failed"]
                    and len(rejected) == report.get("rejected", 0)
                    and len(skipped) == report.get("skipped", 0)
                    and skipped == report.get("skipped_indices", skipped))
    # The verifier enforces a contiguous settled prefix in every chain.
    # Each free lane contributes only its first never-reserved draft.
    ready = _ready(pointer, plan, report, rows, len(unsent - occupied), len(occupied), pooled)
    terminal = terminal_count(report)
    closed = not report["active"] and not report["held"] and terminal == report["total"]
    window = None
    if chain:
        # A pre-pool worker may overlap only while finishing its last audits.
        tail = (not report["held"] and terminal + report["active"] == report["total"]
                and report["stages"]["audit"] == report["active"])
        window = dict(x=plan["parallel"], active=report["active"], occupied=len(occupied),
                      tail=tail, operations=frozenset(rows))
    return (pairs, failures, spans, ready, window), closed


def _revision(root):
    # A ledger may be updated in its WAL. Do not cache a mixed cut.
    revision = []
    for path in (root / "lab.db", root / "lab.db-wal", root / "objects", root.parent / "timing"):
        try:
            st = path.lstat()
            revision.append((st.st_ino, st.st_mtime_ns, st.st_size))
        except FileNotFoundError:
            revision.append(None)
    return tuple(revision)


def _batch(pointer, key, now, pooled, reports=None):
    root, plan, receipt = status._approval(pointer, key, now)
    revision = _revision(root)
    cached = _closed.get(pointer)
    if cached and cached[:2] == (key, revision) and 0 <= now - cached[2] < TTL:
        status._require(status._read(pointer) == key)
        return cached[3]
    # Reuse only the exact historical report verified in this HTTP request.
    prior = (reports or {}).get(key)
    checked = prior[1] if prior and prior[0] == revision else None
    result, closed = _project(pointer, key, now, root, plan, receipt, pooled, checked)
    status._require(status._read(pointer) == key)
    if closed:
        # Active timing files can refresh during a read. The verifier clips
        # those transitions to now, and only a stable closed batch is cached.
        status._require(revision == _revision(root))
        # Only clocks from closed studies. Re-clip at every requested cutoff.
        _closed[pointer] = key, revision, now, result
    return result


def _coverage(spans, since, now):
    lengths, coverage = [], []
    cursor = since
    for start, end in sorted(spans):
        start, end = max(start, since), min(end, now)
        if start < end:
            lengths.append(end - start)
            if cursor < end:
                coverage.append(end - max(cursor, start))
                cursor = end
    return fsum(lengths), fsum(coverage)


def _unknown(now, unavailable=1):
    return dict(at=now, pairs=None, failed=None, ready=None, average=None, busy_average=None,
                busy_s=None, unavailable=unavailable)


def _shared_ready(current, windows, signed):
    """Count launches against one X, even when active grants have different depths."""
    limit = windows[current][0]["x"]
    occupied = ready = 0
    seen = set()
    for name, (window, eligible) in windows.items():
        status._require(seen.isdisjoint(window["operations"]))
        seen.update(window["operations"])
        if name != current and not window["occupied"]:
            continue
        status._require(window["x"] == limit and window["active"] <= window["occupied"])
        occupied += window["occupied"]
        if name != current and not signed[name][1]:
            status._require(window["tail"])
        elif name == current or window["active"]:
            ready += eligible
    status._require(occupied <= limit)
    return min(ready, limit - occupied)


def _summary(lab, now, reports=None):
    status._require(lab == status.shift.LAB and lab.resolve() == lab)
    current = status._pointer()
    if current is None:
        return _unknown(now)
    pairs = failed = ready = unavailable = 0
    spans, seen = [], set()
    studies = {item.pointer: item for item in status.grant.agenda.STUDIES if item.name.startswith("pursuit-")}
    signed = hypothesis_status._inventory(studies)
    windows = {}
    since = now - WINDOW
    for name in status.BATCHES:
        pointer = lab / name
        try:
            pointer.lstat()
        except FileNotFoundError:
            continue
        try:
            key = status._read(pointer)
            status._require(key not in seen)
            seen.add(key)
            if name in signed:
                status._require(signed[name][0] == key)
            receipts, failures, intervals, unsent, window = _batch(pointer, key, now, name in signed and signed[name][1], reports)
            if window is not None:
                windows[name] = window, unsent
            elif pointer == current:
                ready = unsent
            pairs += sum(since < end <= now for end in receipts)
            failed += sum(since < paid <= now for paid in failures)
            spans.extend(intervals)
        except status.analysis_status.ERRORS:
            unavailable += 1
    status._require(current == status._pointer() and signed == hypothesis_status._inventory(studies))
    if unavailable or not seen:
        return _unknown(now, unavailable or 1)
    status._require(windows.keys() == signed.keys())
    if current.name in windows:
        ready = _shared_ready(current.name, windows, signed)
    total, busy = _coverage(spans, since, now)
    return dict(at=now, pairs=pairs, ready=ready, failed=failed, average=total / WINDOW,
                busy_average=total / busy if busy else None, busy_s=busy, unavailable=0)


def summary(lab, now=None, *, closed_reports=None):
    """Return only counters and durations for the last wall-clock hour, independent of chart filters."""
    now = time.time() if now is None else now
    if type(now) not in (int, float) or not 0 < now < 253402300800 or not isfinite(now):
        return _unknown(None)
    try:
        with _lock:
            return _summary(Path(lab).absolute(), now, closed_reports)
    except status.analysis_status.ERRORS:
        return _unknown(now)
