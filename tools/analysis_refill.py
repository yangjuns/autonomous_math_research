"""Stream work from one pre-approved refill batch. This service cannot create a grant."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
import signal
import sqlite3
from threading import Event
import time

import funding
from lab import shift
from tools import analysis_status, growth_study, review_integrity

SEATS = 30
TASKS = 120
POLL = 5
STAGES = ("propose", "derive", "verify")


def released(parent, now, timeout):
    """A held parent keeps its seat until its own hard timeout, even if it returned early."""
    ready, seen = set(), set()
    for row in parent["proposers"]:
        number = row["number"]
        if type(number) is not int or not 1 <= number <= SEATS or number in seen:
            raise ValueError("invalid parent seat")
        seen.add(number)
        start = row.get("start")
        if row["state"] in ("done", "failed") or (
            row["state"] in ("held", "expired") and type(start) in (float, int)
            and 0 < start <= now - timeout
        ):
            ready.add(number - 1)
    return ready


def ledger(folder, grant, operations, now):
    """Read only operation keys, billing flags, timestamps and leases. No answer text."""
    settled, live = set(), set()
    with review_integrity._ledger(folder / "trial") as db:
        if db.execute("SELECT paused FROM control").fetchone()[0]:
            raise PermissionError("batch paused")
        rows = db.execute("""
            SELECT m.id,m.cost,m.bound,m.breach,m.result IS NOT NULL,m.settled,h.at,l.expiry
            FROM model_calls m LEFT JOIN history h ON h.attempt=m.id AND h.outcome='started'
            LEFT JOIN cohort_leases l ON l.operation=m.id""")
        for op, cost, bound, breach, result, end, start, expiry in rows:
            job = operations.get(op)
            if (job is None or job in settled or job in live or breach or bound != grant.RATE.bound
                    or not start):
                raise PermissionError("unmatched reservation or breach")
            if cost is not None and type(cost) is int and 0 <= cost <= bound and result and end and end >= start:
                settled.add(job)
            elif (cost is None and not result and end is None and expiry
                  and now < min(expiry, start + grant.RATE.timeout)):
                live.add(job)
            else:
                raise PermissionError("unsettled or invalid operation")
    return settled, live


def candidates(seats, settled, started):
    """Each seat advances on its own proposal receipt, independent of later stages."""
    for seat in sorted(seats):
        for i in range(seat, TASKS, SEATS):
            if (i, "propose") not in settled:
                if (i, "propose") not in started:
                    yield i, "propose"
                break
    for stage, prior in (("verify", "derive"), ("derive", "propose")):
        for i in range(TASKS):
            if (i, prior) in settled and (i, stage) not in started:
                yield i, stage


def run(folder, plan, grant, protocol, halt, *, spacing=0):
    path = folder / "refill-state.json"
    operations = {grant.operation(i, stage): (i, stage) for stage in STAGES for i in range(TASKS)}
    if len(operations) != TASKS * len(STAGES) or grant.MAX_CALLS != len(operations):
        raise ValueError("invalid refill scope")
    state = funding.read(path) if path.exists() else dict(key=folder.name, issued=[], denied=[], stop=False)
    if state["key"] != folder.name or path.is_symlink():
        raise ValueError("wrong refill state")
    if state["stop"]:
        return
    skipped = set(state["denied"])
    issued = set(state["issued"])
    if (skipped | issued) - operations.keys() or skipped & issued:
        raise ValueError("invalid dispatch history")
    cutoff = plan["expires"] - grant.RATE.timeout - 45
    pending = {}

    def stopped():
        return halt.is_set() or growth_study._stopped() or time.time() >= cutoff

    def dispatch(i, stage):
        if stopped():
            return "blocked"
        try:
            reply = grant.call(i, stage)
            if reply["state"] not in ("done", "failed", "blocked"):
                halt.set()
            return reply["state"]
        except Exception:
            halt.set()
            raise

    def collect(job):
        result = pending.pop(job).result()
        if result == "blocked":
            op = grant.operation(*job)
            issued.remove(op)
            skipped.add(op)
            state["issued"].remove(op)
            state["denied"].append(op)
            funding.save(path, state)

    reason = "stopped"
    # Exiting this context waits for all running calls to settle, even on SIGTERM.
    with ThreadPoolExecutor(max_workers=grant.WORKERS) as pool:
        while not stopped():
            for job, future in list(pending.items()):
                if future.done():
                    collect(job)
            now = time.time()
            try:
                settled, live = ledger(folder, grant, operations, now)
            except PermissionError:
                reason = "ledger"
                break
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_BUSY):
                    raise
                halt.wait(POLL)
                continue
            parent = analysis_status.summary(now, parent_only=True)
            if not parent:
                halt.wait(POLL)
                continue
            active = parent["active"]
            if type(active) is not int or not 0 <= active <= grant.WORKERS:
                raise ValueError("invalid parent activity")
            seats = released(parent, now, grant.RATE.timeout)
            # Count the union: a worker can be preparing its first reservation,
            # or finishing after its lease has already disappeared.
            free = grant.WORKERS - active - len(live | pending.keys())
            started = settled | live | {operations[op] for op in issued | skipped}
            ready = list(candidates(seats, settled, started))
            if not ready and not pending and not live and len(seats) == SEATS:
                reason = "finished"
                break
            for i, stage in ready:
                if free <= 0 or stopped():
                    break
                op = grant.operation(i, stage)
                if not protocol.allow(folder, i, stage):
                    skipped.add(op)
                    state["denied"].append(op)
                    funding.save(path, state)
                    continue
                if stopped():
                    break
                # Record before submission. An interrupted handoff is never retried.
                issued.add(op)
                state["issued"].append(op)
                funding.save(path, state)
                pending[i, stage] = pool.submit(dispatch, i, stage)
                free -= 1
                if spacing and halt.wait(spacing):
                    break
            halt.wait(POLL)
        state.update(stop=True, reason=reason, at=time.time())
        funding.save(path, state)
    for job in list(pending):
        collect(job)
    funding.save(path, dict(state, drained_at=time.time()))


def main():
    from tools import analysis_refill_grant as grant, analysis_refill_protocol as protocol
    halt = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: halt.set())
    pointer = shift.LAB / grant.POINTER
    key = funding.read(pointer)
    folder, plan = funding.load(shift.LAB / "funding", key)
    decision = funding.read(folder / "decision.json")
    if (pointer.is_symlink() or folder.resolve() != folder or decision["key"] != key
            or decision["state"] != "approved" or decision["auto_start"] is not True
            or decision["cap"] != plan["cap"] or decision["expires"] != plan["expires"]
            or not plan["start"] <= decision["time"] <= time.time() < plan["expires"]):
        raise PermissionError("inactive refill")
    with (folder / "refill-service.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(folder, plan, grant, protocol, halt, spacing=1.0)


if __name__ == "__main__":
    main()
