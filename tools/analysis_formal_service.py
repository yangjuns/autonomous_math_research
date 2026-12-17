"""Dispatch only previously approved formalization work from the two review ledgers."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
from pathlib import Path
import signal
import sqlite3
from threading import Event
import time

import funding
from lab import shift
from tools import analysis_grant as parent, analysis_refill_grant as refill
from tools import analysis_refill, growth_study, review_integrity

POLL = 5
SPACING = 1
SIZE = 120
STAGES = ("formalize", "repair")
SOURCES = (parent, refill)


def sources():
    """Map each frozen source's local verify operation to a disjoint candidate id."""
    for n, controller in enumerate(SOURCES):
        pointer = shift.LAB / controller.POINTER
        if pointer.is_symlink():
            raise PermissionError("invalid source pointer")
        folder, _ = funding.load(shift.LAB / "funding", funding.read(pointer))
        ids = {controller.operation(i, "verify"): n*SIZE+i for i in range(SIZE)}
        yield folder, ids, controller.RATE.bound


def completed(inputs, now):
    # This index is only a filter. The protocol validates the full receipt chain.
    result = set()
    for folder, ids, bound in inputs:
        with review_integrity._ledger(folder/"trial") as db:
            rows = db.execute("""SELECT id FROM model_calls
                                 WHERE result IS NOT NULL AND breach=0 AND bound=?
                                 AND typeof(cost)='integer' AND cost BETWEEN 0 AND bound
                                 AND settled>0 AND settled<=?""", (bound, now))
            result.update(ids[op] for op, in rows if op in ids)
    return result


def candidates(verified, settled, started):
    for stage in ("repair", "formalize"):
        for i in sorted(verified):
            if (i, stage) in started:
                continue
            if stage == "formalize" or (i, "formalize") in settled:
                yield i, stage


def run(folder, plan, halt, *, grant=None):
    if grant is None:
        from tools import analysis_formal_grant as grant
    ops = {grant.operation(i, stage): (i, stage) for i in range(2*SIZE) for stage in STAGES}
    if (len(ops) != grant.MAX_CALLS or grant.MAX_CALLS != 480 or grant.WORKERS != 30
            or grant.RATE.timeout != 900 or plan["source"] != grant.protocol.source()):
        raise ValueError("invalid formalization scope")
    inputs = tuple(sources())
    path = folder / "formal-state.json"
    if path.is_symlink():
        raise ValueError("invalid state path")
    state = funding.read(path) if path.exists() else dict(key=folder.name, issued=[], denied=[], stop=False)
    if state["key"] != folder.name or type(state["stop"]) is not bool:
        raise ValueError("invalid formalization state")
    if state["stop"]:
        return
    issued, denied = set(state["issued"]), set(state["denied"])
    if (issued | denied) - ops.keys() or issued & denied:
        raise ValueError("invalid dispatch history")
    cutoff = plan["expires"] - grant.RATE.timeout - 45
    pending, waiting = {}, {}

    def stopped():
        return halt.is_set() or growth_study._stopped() or time.time() >= cutoff

    def save():
        state.update(issued=sorted(issued), denied=sorted(denied))
        funding.save(path, state)

    def dispatch(job):
        if stopped():
            return "blocked"
        try:
            status = grant.call(*job)["state"]
            if status not in ("done", "failed", "blocked"):
                halt.set()
            return status
        except Exception:
            halt.set()
            raise

    def collect():
        for job, future in list(pending.items()):
            if future.done():
                del pending[job]
                if future.result() == "blocked":
                    op = grant.operation(*job)
                    issued.remove(op)
                    denied.add(op)
                    save()

    reason = "stopped"
    next_start = 0
    with ThreadPoolExecutor(max_workers=grant.WORKERS) as pool:
        while not stopped():
            tick = time.monotonic() + POLL
            collect()
            now = time.time()
            try:
                settled, live = analysis_refill.ledger(folder, grant, ops, now)
                if plan["source"] != grant.protocol.source():
                    raise PermissionError("changed source")
                verified = completed(inputs, now)
            except PermissionError:
                reason = "ledger"
                break
            except sqlite3.OperationalError as exc:
                if getattr(exc, "sqlite_errorcode", 0) & 255 not in (sqlite3.SQLITE_LOCKED, sqlite3.SQLITE_BUSY):
                    raise
                halt.wait(POLL)
                continue
            free = grant.WORKERS - len(live | pending.keys())
            started = live | settled | {ops[op] for op in issued | denied}
            for job in candidates(verified, settled, started):
                if free <= 0 or stopped() or time.monotonic() >= tick:
                    break
                if job in waiting and not waiting[job].exists():
                    continue
                delay = next_start - time.monotonic()
                if delay > 0 and halt.wait(min(delay, max(0, tick-time.monotonic()))):
                    break
                if stopped() or time.monotonic() >= tick:
                    break
                op = grant.operation(*job)
                try:
                    # _body includes protocol.body and validates the exact approved payload.
                    grant._body(*job, folder)
                except FileNotFoundError as exc:
                    if exc.filename and Path(exc.filename).parent == folder / "compile":
                        waiting[job] = Path(exc.filename)
                    continue
                except (BlockingIOError, sqlite3.OperationalError):
                    continue
                except (ValueError, KeyError, TypeError, IndexError, PermissionError, RecursionError):
                    denied.add(op)
                    save()
                    continue
                if stopped():
                    break
                # Persist before handoff. A crash in this gap cannot cause a second dispatch.
                issued.add(op)
                save()
                pending[job] = pool.submit(dispatch, job)
                next_start = time.monotonic() + SPACING
                free -= 1
            halt.wait(max(0, min(tick-time.monotonic(), cutoff-time.time())))
        state.update(stop=True, reason=reason, at=time.time())
        save()
    collect()
    state.update(drained_at=time.time())
    save()


def main():
    from tools import analysis_formal_grant as grant
    halt = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: halt.set())
    pointer = shift.LAB / grant.POINTER
    key = funding.read(pointer)
    folder, plan = funding.load(shift.LAB / "funding", key)
    decision = funding.read(folder / "decision.json")
    if (pointer.is_symlink() or folder.resolve() != folder or decision["key"] != key
            or decision["state"] != "approved" or decision["auto_start"] is not True
            or decision["cap"] != plan["cap"] or plan["cap"] != grant.CAP
            or decision["expires"] != plan["expires"]
            or not plan["start"] <= decision["time"] <= time.time() < plan["expires"]):
        raise PermissionError("inactive formalization grant")
    with (folder / "formal-service.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run(folder, plan, halt, grant=grant)


if __name__ == "__main__":
    main()
