"""Dispatch once per operation inside an existing approved stream. Never activate a grant."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import fcntl
import signal
import sqlite3
from threading import Event
import time

import funding
from lab import shift
from tools import growth_study, review_integrity

SPACING = 0.35
POLL = 3
GROUPS = ("propose", "verify", "formalize", "derive")


def ledger(folder, grant, operations, now):
    """Use the same snapshot for the grant's stop rules and the activity counts."""
    settled, live, dropped = set(), set(), set()
    with review_integrity._ledger(folder / "trial") as db:
        db.execute("BEGIN")
        if grant.halted(db, now):
            raise PermissionError("stream stopped")
        for op, result, cost in db.execute("SELECT id,result,cost FROM model_calls"):
            job = operations.get(op)
            if job is None:
                raise PermissionError("unknown operation")
            if result is None:
                live.add(job)
            else:
                settled.add(job)
                if cost is None and result == grant.TRANSPORT_RESULT:
                    dropped.add(job[0])
    return settled, live, dropped


def choose(grant, ready, active, started, settled, dropped, turn):
    """Keep one proposal per seat, with independent budgets for review and formal work."""
    if len(active) >= grant.WORKERS:
        return None, turn
    counts = {group: 0 for group in GROUPS}
    busy = set()
    for i, stage in active:
        busy.add(i)
        counts["formalize" if stage == "repair" else stage] += 1
    limits = dict(propose=grant.PROPOSERS, verify=30, formalize=30, derive=grant.WORKERS)
    choices = {}
    for i, stage in ready:
        if (type(i) is not int or not 0 <= i < grant.END_ID or stage not in grant.STAGES
                or i in dropped or i in busy or (i, stage) in started):
            continue
        group = "formalize" if stage == "repair" else stage
        if counts[group] >= limits[group] or group in choices:
            continue
        if stage == "propose":
            if i < grant.START_ID:
                continue
            # Earlier generations in this seat must have receipts. A transport
            # receipt frees the seat, but cannot seed the dropped job's children.
            if any((j, stage) not in settled or (j, stage) in active
                   for j in range(i - grant.PROPOSERS, grant.START_ID - 1, -grant.PROPOSERS)):
                continue
        elif i >= grant.START_ID and (i, grant.STAGES[grant.STAGES.index(stage) - 1]) not in settled:
            continue
        choices[group] = (i, stage)
    for offset in range(len(GROUPS)):
        index = (turn + offset) % len(GROUPS)
        if GROUPS[index] in choices:
            return choices[GROUPS[index]], (index + 1) % len(GROUPS)
    return None, turn


def run(folder, plan, grant, protocol, halt, *, pointer=None):
    path = folder / "stream-state.json"
    operations = {grant.operation(i, stage): (i, stage) for stage in grant.STAGES
                  for i in range(grant.START_ID if stage == "propose" else 0, grant.END_ID)}
    if len(operations) != grant.END_ID * len(grant.STAGES) - grant.START_ID or path.is_symlink():
        raise ValueError("invalid stream scope")
    state = funding.read(path) if path.exists() else dict(key=folder.name, issued=[], denied=[], stop=False)
    if state["key"] != folder.name:
        raise ValueError("wrong stream state")
    if state["stop"]:
        return
    issued, denied = set(state["issued"]), set(state["denied"])
    if (issued | denied) - operations.keys() or issued & denied:
        raise ValueError("invalid dispatch history")
    attempted = {operations[op] for op in issued}
    skipped = {operations[op] for op in denied}
    cutoff = plan["expires"] - grant.RATE.timeout - 45
    pending = {}

    def stopped():
        return (halt.is_set() or growth_study._stopped() or time.time() >= cutoff
                or (pointer is not None and (pointer.is_symlink() or funding.read(pointer) != folder.name)))

    def dispatch(job):
        try:
            if stopped():
                return "blocked"
            reply = grant.call(*job)
            status = reply["state"]
            if status == "held" and reply.get("error") == "transport":
                return "transport"
            if status not in ("done", "failed", "blocked"):
                halt.set()
            return status
        except Exception:
            halt.set()
            return "error"

    def collect():
        completed = [job for job, future in pending.items() if future.done()]
        for job in completed:
            if pending.pop(job).result() == "blocked":
                op = grant.operation(*job)
                attempted.remove(job)
                skipped.add(job)
                state["issued"].remove(op)
                state["denied"].append(op)
                funding.save(path, state)
        return bool(completed)

    ready, refresh, turn = [], 0, 0
    reason = "stopped"
    with ThreadPoolExecutor(max_workers=grant.WORKERS) as pool:
        while not stopped():
            if collect():
                refresh = 0
            try:
                settled, live, dropped = ledger(folder, grant, operations, time.time())
                active = live | pending.keys()
                started = attempted | settled | live
                if len(started) >= grant.MAX_CALLS:
                    reason = "limit"
                    break
                if len(active) < grant.WORKERS and time.monotonic() >= refresh:
                    try:
                        ready = protocol.candidates(folder) or []
                    except FileNotFoundError:
                        ready = []
                    refresh = time.monotonic() + POLL
            except PermissionError:
                reason = "ledger"
                break
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_BUSY):
                    raise
                halt.wait(POLL)
                continue
            job, turn = choose(grant, ready, active, started | skipped, settled, dropped, turn)
            if job is None:
                # An empty list can mean the upstream receipt is still on its way.
                if pending:
                    wait(pending.values(), timeout=POLL, return_when=FIRST_COMPLETED)
                else:
                    halt.wait(POLL)
                continue
            if stopped():
                break
            # Persist before submission. A crash in the handoff must never cause replay.
            attempted.add(job)
            state["issued"].append(grant.operation(*job))
            state["at"] = time.time()
            funding.save(path, state)
            pending[job] = pool.submit(dispatch, job)
            halt.wait(SPACING)
        state.update(stop=True, reason=reason, at=time.time())
        funding.save(path, state)
    # Context exit joins in-flight workers, including during signal and cutoff shutdown.
    collect()
    funding.save(path, dict(state, drained_at=time.time()))


def main():
    from tools import analysis_stream_grant as grant, analysis_stream_protocol as protocol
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
        raise PermissionError("inactive stream")
    with (folder / "stream-service.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(folder, plan, grant, protocol, halt, pointer=pointer)


if __name__ == "__main__":
    main()
