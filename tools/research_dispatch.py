"""Role-specific scheduling for the existing signed research chains.

The original research_pools module is pinned by both research and Lean
invoices. Keep it as the source of the queue schema, prompts, recovery and
receipt transitions. This dispatcher owns only concurrency and selection.
"""

import argparse
import logging
import os
import signal
import sqlite3
import threading
import time
from concurrent.futures import FIRST_COMPLETED, wait

from tools import research_pools as engine
from tools import review_integrity

home = engine.home
ROLES = {
    "thinker": "thinker",
    "screen": "screener",
    "research": "researcher",
    "review": "reviewer",
}
LIMITS = {"thinker": 3, "screener": 3, "researcher": 10, "reviewer": 3}


def snapshot(root=None):
    """Read queue lengths and independent worker counts at one SQLite cut."""
    root = root or home()
    data = {
        "state": "offline",
        "updated": 0,
        "reason": "",
        "low": engine.LOW,
        "high": engine.HIGH,
        "pools": {role: {"active": 0, "limit": n} for role, n in LIMITS.items()},
        "queue": dict.fromkeys(
            ("thinking", "screen", "ready", "review", "research"), 0
        ),
        "totals": dict.fromkeys(("accepted", "rejected", "failed", "held"), 0),
        "recent": [],
    }
    if not (root / "lab.db").exists():
        return data
    with review_integrity._ledger(root) as db:
        db.execute("BEGIN")
        updated, state, reason = db.execute(
            "SELECT updated,state,reason FROM pool_control"
        ).fetchone()
        if state in ("running", "paused") and not -5 <= time.time() - updated <= 60:
            state, reason = "stale", "调度心跳已过期，任务状态待核对"
        data.update(state=state, reason=reason, updated=updated)
        for (status, stage), n in engine._counts(db).items():
            if status == "busy":
                data["pools"][ROLES[stage]]["active"] += n
            elif status == "waiting":
                key = {"thinker": "thinking", "research": "ready"}.get(stage, stage)
                data["queue"][key] += n
            else:
                data["totals"][status] += n
        data["recent"] = [
            {"id": uid[:10], "state": engine.STATES[state], "at": at}
            for uid, state, at in db.execute(
                "SELECT uid,state,changed FROM pool_jobs ORDER BY changed DESC LIMIT 6"
            )
        ]
    return data


def legacy_seats():
    """Account for outstanding pre-autonomous leases by their actual role."""
    from lab import shift
    from tools import hypothesis_pool, hypothesis_status

    if not any(
        hypothesis_pool._owner(p) is not None
        for p in (shift.LAB / "hypothesis-pool").glob("seat-*")
    ):
        return {}
    old = hypothesis_status.read()
    if old["live"] is None or old["held"] or old["ready"]:
        return LIMITS
    roles = old["roles"]
    return {
        "thinker": roles["thinker_draft"],
        "screener": roles["thinker_audit"],
        "researcher": roles["research_draft"],
        "reviewer": roles["research_audit"],
    }


class Scheduler(engine.Scheduler):
    def __init__(
        self, root, billing, topics, *, limits=LIMITS, low=engine.LOW, high=engine.HIGH
    ):
        super().__init__(root, billing, topics, limits=limits, low=low, high=high)

    def _pick(self, role):
        if role not in ("screener", "reviewer"):
            return super()._pick(role)
        stage = "screen" if role == "screener" else "review"
        return self.sql(
            """SELECT * FROM pool_jobs WHERE state='waiting' AND stage=?
                          ORDER BY changed,uid LIMIT 1""",
            (stage,),
        ).fetchone()

    def _start(self, row):
        if row["stage"] != "screen":
            return super()._start(row)
        # Screening uses the hypothesis's existing authorization. It never
        # activates a second invoice or takes a final-review executor.
        key = row["grant_key"]
        if not key:
            raise ValueError("missing screening grant")
        if time.time() + self.billing.RATE.timeout >= self.billing.expires(key):
            return self._mark(row, "failed", "expired")
        try:
            prompt = self._prepare(row)
        except ValueError:
            return self._mark(row, "failed", "invalid_input")
        self.sql(
            "UPDATE pool_jobs SET prompt=?,state='busy',changed=? WHERE uid=?",
            (engine._json(prompt), time.time(), row["uid"]),
        )
        job = self.sql("SELECT * FROM pool_jobs WHERE uid=?", (row["uid"],)).fetchone()
        future = self.workers["screener"].submit(
            self.billing.call, key, engine._op(job), prompt
        )
        self.pending[future] = job

    def tick(self, *, paused=False, legacy=None):
        self.harvest()
        counts = engine._counts(self.store.db)
        if any(state == "held" for state, _ in counts):
            return self.heartbeat("paused", "有未核清的请求，保留预留并暂停新派发")
        if (
            self.sql("SELECT resume_after FROM pool_control").fetchone()[0]
            > time.time()
        ):
            return self.heartbeat(
                "paused", "派发前核对未通过，已确认未发送，稍后重新检查"
            )
        if paused or not self.billing.ready():
            return self.heartbeat("paused", "暂停标记、预算、复核或授权时限阻止新派发")

        ready = counts["waiting", "research"]
        filling = self.sql("SELECT filling FROM pool_control").fetchone()[0]
        if ready >= self.high or ready < self.low:
            filling = ready < self.low
            self.sql("UPDATE pool_control SET filling=?", (int(filling),))
        stock = ready + sum(
            counts[state, stage]
            for state in ("busy", "waiting")
            for stage in ("screen", "thinker")
        )
        if time.monotonic() >= self.next_seed:
            self.note = ""
        # Each stage has a distinct executor and capacity. There is no
        # shared review quota and neither queue can borrow the other's slots.
        for stage, role in ROLES.items():
            available = (
                self.limits[role] - counts["busy", stage] - (legacy or {}).get(role, 0)
            )
            for _ in range(available):
                row = self._pick(role)
                if (
                    row is None
                    and role == "thinker"
                    and filling
                    and stock < self.high
                    # A protocol rollout drains signed chains before changing
                    # the approved controllers. Receipts and later stages continue.
                    and not os.path.lexists(self.store.root / "DRAIN")
                    and self._seed()
                ):
                    stock += 1
                    row = self._pick(role)
                if row is None:
                    break
                self._start(row)
        self.heartbeat(
            "running",
            "旧批在途按角色占位，结清后自动补入新题"
            if legacy and any(legacy.values())
            else self.note,
        )


def serve():
    from tools import english_topics, screen_billing

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    root = home()
    with engine.exclusive(root):
        engine.cutover(root)
        controller = Scheduler(root, screen_billing, english_topics)
        try:
            while not stop.is_set():
                try:
                    controller.tick(
                        paused=os.path.lexists(root / "PAUSE"), legacy=legacy_seats()
                    )
                except (OSError, ValueError, sqlite3.Error) as exc:
                    logging.getLogger(__name__).error(
                        "dispatch suspended: %s", type(exc).__name__
                    )
                    controller.heartbeat("paused", "输入、签批或账本异常，等待复查")
                    stop.wait(20)
                    continue
                if controller.pending:
                    wait(controller.pending, timeout=2, return_when=FIRST_COMPLETED)
                else:
                    stop.wait(5)
        finally:
            controller.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--serve", action="store_true", help="enable real per-invoice dispatch"
    )
    if parser.parse_args().serve:
        os.umask(0o077)
        serve()
    else:
        print(engine._json(snapshot()))
