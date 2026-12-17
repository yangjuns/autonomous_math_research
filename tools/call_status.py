"""Read-only model traffic, independent of the agent roster and spending rollups."""
from contextlib import closing
from functools import lru_cache
import math
import re
import sqlite3
import time

import funding
from lab.store import digest, encode

ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError, RecursionError, RuntimeError)
STAGES = {
    "director": "调度", "research": "研究", "review": "审查", "challenge": "质疑",
    "independent": "独立研究", "propose": "提题", "derive": "推导", "verify": "复核",
    "formalize": "形式化", "repair": "修复",
}
# The controllers name operations by hashing [grant, index, stage]. No prompts
# or answer objects are needed to tell parallel stages apart.
ANALYSIS = {
    "analysis-questions-v1": (120, ("propose", "derive", "verify")),
    "analysis-refill-v1": (120, ("propose", "derive", "verify")),
    "analysis-formal-v1": (240, ("formalize", "repair")),
    "analysis-continuous-v1": (420, ("propose", "derive", "verify", "formalize", "repair")),
}
STREAMS = {"analysis-refill-v1", "analysis-formal-v1", "analysis-continuous-v1"}
POOL = "research-pools-v1"
STREAMS.add(POOL)
COHORT_GRANTS = ANALYSIS.keys() | {"separation-v1", "growth-study-v1", "pro-review-v1", "strong-office-v1", "astra-office-v1"}
COHORT_GRANTS.add(POOL)


@lru_cache(maxsize=4)
def _stages(grant):
    size, stages = ANALYSIS[grant]
    return {digest(encode([grant, i, stage])): STAGES[stage]
            for i in range(size) for stage in stages}


def _sources(lab):
    # The dashboard's live ledger roots, excluding backups and scratch copies.
    for name in ("", "research-01", "semantic-01/review", "phase-e", "phase-e-eight", "night/review"):
        if (lab / name / "lab.db").is_file():
            yield lab / name
    for path in lab.glob("astra-*/lab.db"):
        yield path.parent
    for path in (lab / "night").glob("*/*/start.json"):
        yield path.parent
    # Read active grants last, especially on the first (cold archive) poll.
    for folder in (lab / "funding").glob("*/trial"):
        yield folder


def _approval(folder):
    for name in ("decision.json", "plan.json"):
        if (folder / name).is_symlink():
            raise ValueError("indirect approval")
    _, plan = funding.load(folder.parent, folder.name)
    receipt = funding.read(folder / "decision.json")
    if (receipt["key"] != folder.name or receipt["state"] != "approved"
            or receipt["cap"] != plan["cap"] or receipt.get("expires", plan["expires"]) != plan["expires"]):
        raise ValueError("unmatched approval")
    return plan, receipt


def _read(root, *, defer_separation=False):
    path = root / "lab.db"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.1)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "model_calls" not in tables and "control" in tables:
            return [], {}  # Pre-API stores.
        claims = dict(db.execute("SELECT id,spec FROM claims WHERE current=1"))
        if defer_separation and claims.keys() & COHORT_GRANTS == {"separation-v1"}:
            # The signed study verifier reads this ledger in its own transaction.
            # Avoid a second history join for rows that would be discarded.
            return (), claims
        # Some serial ledgers predate the cohort table.
        peers = "cohort_leases" if "cohort_leases" in tables else (
            "(SELECT NULL operation,NULL cohort,NULL plan,NULL expiry WHERE 0)")
        rows = db.execute(f"""
            SELECT m.id, m.cost, m.breach, m.result IS NOT NULL AS returned, m.settled,
                   h.at AS start, h.actor, h.tactic, h.inputs=m.inputs AS matched,
                   t.at AS finished, t.outcome, w.expiry AS serial, l.expiry, l.cohort,
                   h.direction='research '||l.plan AS same_plan
            FROM model_calls m
            LEFT JOIN history h ON h.attempt=m.id AND h.outcome='started'
            LEFT JOIN history t ON t.attempt=m.id AND t.outcome!='started'
            LEFT JOIN workflow w ON w.lease=m.id
            LEFT JOIN {peers} l ON l.operation=m.id
        """).fetchall()
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("ambiguous lifecycle")
    return rows, claims


@lru_cache(maxsize=1024)
def _closed(root, source, revision):
    # Only Step 4 writes a final end.json. Live and reconcilable batches
    # always get a new SQLite read transaction, including active WAL writes.
    rows, claims = _read(root)
    if any(row["finished"] is None for row in rows):
        raise ValueError("missing terminal event in closed ledger")
    return [_project(row, root, source, None, claims, None, math.inf) for row in rows]


def _timestamp(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid timestamp")
    return value


def _transport(folder, op, start, now):
    if not re.fullmatch("[0-9a-f]{64}", op):
        raise ValueError("invalid timing key")
    path = folder / "timing" / op
    if path.resolve() != path:
        raise ValueError("indirect timing")
    if not path.is_file():
        return None, None
    if path.stat().st_size > 2048:
        raise ValueError("oversize timing record")
    mark = funding.read(path)
    sent = _timestamp(mark["at"])
    last = sent + _timestamp(mark["ms"]) / 1000
    if not start <= sent <= last <= now + 1:
        raise ValueError("unmatched timing")
    state = mark["state"]
    if state == "sent":
        return "sent", last
    if mark.get("status") == 200:
        if state == "headers":
            return "headers", last
        if state in ("response.created", "response.in_progress", "data"):
            return "streaming", last
    return None, None


def _project(row, root, source, approval, claims, grant, now):
    start = _timestamp(row["start"])
    model = row["actor"]
    if (not row["matched"] or not isinstance(model, str)
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,95}", model)
            or re.search(r"sk-|AIza|token:|password|[A-Za-z0-9_]{32}", model, re.I)):
        raise ValueError("invalid dispatch metadata")
    if start > now:
        return None
    op = row["id"]
    stage = STAGES.get(row["tactic"], "模型调用")
    if grant in ANALYSIS:
        stage = _stages(grant)[op]
    if grant == POOL:
        from tools import pool_billing, screen_billing
        if not approval:
            raise ValueError("missing pool approval")
        plan, receipt = approval
        key = receipt["key"]
        if (claims[grant] != digest(encode(receipt))
                or receipt != pool_billing._decision(plan, key, receipt["time"])):
            raise ValueError("unmatched pool operation")
        labels = {"thinker": "Thinker 提题", "screen": "Reviewer 筛选", "review": "Reviewer 复审"}
        labels.update({f"research{i}": f"Researcher 第 {i} 问" for i in range(1, plan["depth"]+1)})
        name = {pool_billing._operation(key, k): k for k in labels}[op]
        stage = labels[name]
        if name == "screen" and "screen_provider" in plan:
            stage = "Screener 筛选"
        expected_model = screen_billing.rate_for(plan, name).model
    if approval:
        plan, receipt = approval
        if grant != POOL:
            expected_model = plan["provider"]["model"]
        if model != expected_model or not receipt["time"] <= start < plan["expires"]:
            raise ValueError("dispatch outside grant")
    # Reconciliation can move settled long after the actual end of a call.
    end = row["finished"] if row["finished"] is not None else row["settled"]
    deadline = transport = last = None
    if end is not None:
        if not start <= _timestamp(end) <= now:
            raise ValueError("invalid terminal time")
        if row["cost"] is None:
            state = "held"
        elif row["outcome"] == "success" and row["returned"] and not row["breach"]:
            state = "success"
        else:
            state = "failed"
    else:
        state = "held"
        lease = row["expiry"] if row["cohort"] and row["same_plan"] else row["serial"]
        if (lease and row["cost"] is None and not row["breach"] and not row["returned"]
                and row["outcome"] is None):
            # reserve() adds a 30s settlement grace period to the provider timeout.
            deadline = _timestamp(lease) - 30
            if approval:
                deadline = min(lease, start + plan["provider"]["timeout"], plan["expires"])
                if grant == POOL:
                    from lab import model_calls
                    slot = digest(encode(dict(grant=receipt["key"], slot=0)))
                    expected = dict(workers=1, purpose=model_calls.INDEPENDENT_BATCH, plans=[dict(plan=slot)])
                    if row["cohort"] != digest(encode(expected)):
                        raise ValueError("unmatched pool cohort")
                elif grant and (not row["cohort"] or claims[grant] != digest(encode(
                        dict(decision=receipt, cohort=row["cohort"])))):
                    raise ValueError("unmatched cohort")
            # A reservation can fail before send. Its timeout must not create
            # a synthetic interval in the chart, even after the lease expires.
            if grant in STREAMS:
                transport, last = _transport(root.parent, op, start, now)
            else:
                transport = "ledger"
            if transport:
                if now < deadline:
                    state = "inflight"
                else:
                    end = max(start, deadline)
    call = dict(id=digest(encode([source, op]))[:10], model=model, stage=stage,
                start=start, end=end, state=state)
    if state == "inflight":
        call.update(transport=transport, deadline=deadline, last=last)
    return call


def snapshot(lab, now=None, hours=24, *, closed_reports=None):
    """Return redacted intervals overlapping the window and all known model IDs."""
    lab = lab.absolute()
    sources = unavailable = 0
    models, calls, seen = set(), [], set()
    for root in _sources(lab):
        try:
            path = root / "lab.db"
            if path.resolve() != path or not path.is_file():
                raise ValueError("indirect or missing ledger")
            stat = path.stat()
            identity = stat.st_dev, stat.st_ino
            if identity in seen:
                continue
            seen.add(identity)
            source = str(root.relative_to(lab))
            closed = root / "end.json"
            if root.parent.parent == lab / "night" and closed.is_file():
                batch = _closed(root, source, (identity, stat.st_mtime_ns, closed.stat().st_mtime_ns))
                at = time.time() if now is None else now
            else:
                approval = _approval(root.parent) if root.parent.parent == lab / "funding" else None
                rows, claims = _read(root, defer_separation=True)
                grant = next((k for k in claims if k in COHORT_GRANTS), None)
                at = time.time() if now is None else now
                batch, partial = [], False
                if grant == "separation-v1":
                    from tools import separation_status
                    pointer = next((lab / name for name in separation_status.BATCHES
                                    if (lab / name).is_file() and not (lab / name).is_symlink()
                                    and funding.read(lab / name) == root.parent.name), None)
                    if pointer is None or lab != separation_status.shift.LAB:
                        raise ValueError("unmatched separation batch")
                    # Only the signed report distinguishes a rejected call with
                    # a retained reservation from other unpriced (held) calls.
                    if closed_reports is None:
                        batch = separation_status._report(pointer, root.parent.name, at)["calls"]
                    else:
                        from tools.request_throughput import _revision
                        revision = _revision(root)
                        checked = separation_status._report(pointer, root.parent.name, at, cadence=True)
                        if not checked["active"] and not checked["held"] and revision == _revision(root):
                            closed_reports[root.parent.name] = revision, checked
                        batch = [{k:v for k,v in c.items() if k != "confirmed_span"} for c in checked["calls"]]
                    rows = ()
                for row in rows:
                    try:
                        batch.append(_project(row, root, source, approval, claims, grant, at))
                    except ERRORS:
                        partial = True
                if partial:
                    unavailable += 1
            sources += 1
            for call in batch:
                if call is not None and call["start"] <= at:
                    models.add(call["model"])
                    if (call["end"] or call["start"]) >= at - hours * 3600 or call["state"] == "inflight":
                        calls.append(call)
        except ERRORS:
            unavailable += 1
    return dict(time=time.time() if now is None else now, sources=sources, unavailable=unavailable,
                models=sorted(models), calls=calls)
