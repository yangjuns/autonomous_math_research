"""Persistent P vs NP dispatcher. Only --serve may issue paid work."""

import argparse
import fcntl
import json
import logging
import os
import signal
import sqlite3
import threading
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager

from lab import shift
from lab.store import Store, digest, encode

LIMITS = {"thinker": 3, "researcher": 10, "reviewer": 3}
LOW, HIGH = 20, 50
STATES = {
    "waiting": "待派",
    "busy": "执行中",
    "accepted": "模型通过，待独立验收",
    "rejected": "未通过或未决",
    "failed": "失败或过期",
    "held": "未结，停止新增派发",
}
ROLES = {
    "thinker": "thinker",
    "screen": "reviewer",
    "research": "researcher",
    "review": "reviewer",
}
TASK = {
    "thinker": "thinker",
    "screen": "screen",
    "research": "researcher",
    "review": "reviewer",
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS pool_jobs(
 uid TEXT PRIMARY KEY, seed TEXT NOT NULL, depth INTEGER NOT NULL CHECK(depth IN (4,8)),
 grant_key TEXT UNIQUE, stage TEXT NOT NULL, state TEXT NOT NULL, step INTEGER DEFAULT 1,
 priority INTEGER DEFAULT 0, changed REAL NOT NULL, goal TEXT, goal_key TEXT UNIQUE,
 proposal TEXT, previous TEXT, prompt TEXT, reason TEXT);
CREATE INDEX IF NOT EXISTS pool_schedule ON pool_jobs(state, stage, priority DESC, changed);
CREATE TABLE IF NOT EXISTS pool_calls(
 uid TEXT REFERENCES pool_jobs(uid), operation_stage TEXT, request TEXT NOT NULL,
 result TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(uid,operation_stage));
CREATE TABLE IF NOT EXISTS pool_control(
 id INTEGER PRIMARY KEY CHECK(id=1), cursor INTEGER DEFAULT 0, filling INTEGER DEFAULT 1,
 updated REAL DEFAULT 0, state TEXT DEFAULT 'offline', reason TEXT DEFAULT '',
 resume_after REAL DEFAULT 0);
INSERT OR IGNORE INTO pool_control(id) VALUES(1);
"""


def home():
    return shift.LAB / "research-pools"


def _json(obj):
    return encode(obj).decode()


def _body(value):
    return json.loads(value) if value is not None else None


def _op(row):
    return row["stage"] + (str(row["step"]) if row["stage"] == "research" else "")


def _counts(db):
    return Counter(
        {
            (state, stage): n
            for state, stage, n in db.execute(
                "SELECT state,stage,count(*) FROM pool_jobs GROUP BY state,stage"
            )
        }
    )


def snapshot(root=None):
    """Never starts a worker or returns model text."""
    path = (root or home()) / "lab.db"
    result = {
        "state": "offline",
        "updated": 0,
        "reason": "",
        "low": LOW,
        "high": HIGH,
        "recent": [],
        "pools": {r: {"limit": n, "active": 0} for r, n in LIMITS.items()},
        "queue": {"ready": 0, "screen": 0, "review": 0, "thinking": 0, "research": 0},
        "totals": {"accepted": 0, "rejected": 0, "failed": 0, "held": 0},
    }
    if not path.is_file():
        return result
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)
    try:
        db.execute("BEGIN")
        updated, state, reason = db.execute(
            "SELECT updated,state,reason FROM pool_control"
        ).fetchone()
        if state in ("running", "paused") and time.time() - updated > 60:
            state, reason = "stale", "调度心跳已过期，任务状态待核对"
        result.update(state=state, updated=updated, reason=reason)
        for (status, stage), n in _counts(db).items():
            if status == "busy":
                result["pools"][ROLES[stage]]["active"] += n
            elif status == "waiting":
                name = {"thinker": "thinking", "research": "ready"}.get(stage, stage)
                result["queue"][name] += n
            else:
                result["totals"][status] += n
        result["recent"] = [
            {"id": uid[:10], "state": STATES[status], "at": at}
            for uid, status, at in db.execute(
                "SELECT uid,state,changed FROM pool_jobs ORDER BY changed DESC LIMIT 6"
            )
        ]
        return result
    finally:
        db.close()


@contextmanager
def exclusive(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "scheduler.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Scheduler:
    """Only the event loop writes the queue. Workers execute one authorized call."""

    def __init__(self, root, billing, topics, *, limits=LIMITS, low=LOW, high=HIGH):
        self.store = Store(root)
        self.sql = self.store.sql
        self.store.db.executescript(SCHEMA)
        self.billing, self.topics = billing, topics
        self.low, self.high = low, high
        self.limits = limits
        self.workers = {
            role: ThreadPoolExecutor(max_workers=n, thread_name_prefix=role)
            for role, n in limits.items()
        }
        self.pending = {}
        self.next_seed = 0
        self.note = ""
        self.recover()

    def heartbeat(self, state, reason):
        self.sql(
            "UPDATE pool_control SET updated=?,state=?,reason=?",
            (time.time(), state, reason),
        )

    def recover(self):
        # Never assume an interrupted operation failed before reaching the provider.
        for row in self.sql(
            "SELECT * FROM pool_jobs WHERE state IN ('busy','held')"
        ).fetchall():
            result = self.billing.recover(
                row["grant_key"], _op(row), _body(row["prompt"])
            )
            if result["state"] == "unsent" and row["state"] == "busy":
                self._mark(row, "waiting", "confirmed_unsent")
            elif result["state"] in ("done", "failed"):
                self.finish(row, result)
            else:
                self._mark(row, "held", "unknown_settlement")

    def _mark(self, row, state, reason):
        self.sql(
            "UPDATE pool_jobs SET state=?,changed=?,reason=? WHERE uid=?",
            (state, time.time(), reason, row["uid"]),
        )

    def _advance(self, row, answer):
        stage = row["stage"]
        fields = self.topics.validate(
            TASK[stage], answer, proposal=_body(row["proposal"])
        )
        uid = row["uid"]
        if stage == "thinker":
            if self.sql(
                "SELECT 1 FROM pool_jobs WHERE goal_key=?", (fields["key"],)
            ).fetchone():
                return self._mark(row, "rejected", "duplicate")
            self.sql(
                "UPDATE pool_jobs SET proposal=?,goal=?,goal_key=? WHERE uid=?",
                (_json(answer), fields["goal"], fields["key"], uid),
            )
            stage = "screen"
        elif stage == "screen":
            if not fields["accepted"]:
                return self._mark(row, "rejected", "screen")
            score = fields["priority"]
            if type(score) is not int or not 1 <= score <= 10:
                raise ValueError("invalid ranking")
            self.sql("UPDATE pool_jobs SET priority=? WHERE uid=?", (score, uid))
            stage = "research"
        elif stage == "research":
            last = fields["decisive"] or row["step"] == row["depth"]
            self.sql(
                "UPDATE pool_jobs SET previous=?,step=? WHERE uid=?",
                (_json(answer), row["step"] + int(not last), uid),
            )
            stage = "review" if last else "research"
        else:
            # A model's vote is only an intake item. No proof or publication write.
            decisive = self.topics.validate(
                "researcher", _body(row["previous"]), proposal=_body(row["proposal"])
            )["decisive"]
            passed = fields["accepted"] and decisive
            return self._mark(row, "accepted" if passed else "rejected", "model_review")
        self.sql(
            "UPDATE pool_jobs SET stage=?,state='waiting',changed=?,prompt=NULL,reason=NULL "
            "WHERE uid=?",
            (stage, time.time(), uid),
        )

    def finish(self, row, result):
        if result["state"] == "blocked":
            check = self.billing.recover(
                row["grant_key"], _op(row), _body(row["prompt"])
            )
            if check["state"] == "unsent":
                # No POST. Keep the original approval, never create a replacement.
                with self.store.transaction():
                    self._mark(row, "waiting", "confirmed_unsent")
                    self.sql(
                        "UPDATE pool_control SET resume_after=?", (time.time() + 60,)
                    )
                return
            result = check
        with self.store.transaction():
            if result["state"] not in ("done", "failed"):
                return self._mark(row, "held", "unknown_settlement")
            self.sql(
                "INSERT INTO pool_calls VALUES(?,?,?,?,?)",
                (row["uid"], _op(row), row["prompt"], _json(result), time.time()),
            )
            if result["state"] == "failed":
                self._mark(row, "failed", "provider_failure")
            else:
                try:
                    self._advance(row, result["answer"])
                except (ValueError, TypeError, KeyError):
                    self._mark(row, "failed", "invalid_reply")
            self.next_seed = 0

    def harvest(self):
        for future, row in list(self.pending.items()):
            if not future.done():
                continue
            del self.pending[future]
            try:
                result = future.result()
            except Exception as exc:  # noqa: BLE001 - quarantine a crashed worker
                logging.getLogger(__name__).error(
                    "receipt unavailable %s %s", row["uid"][:10], type(exc).__name__
                )
                result = {"state": "held"}
            self.finish(row, result)

    def _seed(self):
        from tools.pool_topics import HistoricalSeed

        if self.next_seed > time.monotonic():
            return False
        feedback = [
            _body(r[0])
            for r in self.sql(
                "SELECT previous FROM pool_jobs WHERE state='accepted' ORDER BY changed DESC LIMIT 12"
            )
        ]
        objections = [
            (r[0], _body(r[1])["answer"])
            for r in self.sql(
                "SELECT j.goal,c.result FROM pool_jobs j JOIN pool_calls c ON j.uid=c.uid "
                "AND c.operation_stage=j.stage WHERE j.state='rejected' AND j.stage IN ('screen','review') "
                "ORDER BY j.changed DESC LIMIT 12"
            )
        ]
        index = self.sql("SELECT cursor FROM pool_control").fetchone()[0]
        for _ in range(24):
            try:
                seed = self.topics.seed(index, feedback, objections=objections)
            except HistoricalSeed:
                index += 1
                self.sql("UPDATE pool_control SET cursor=?", (index,))
                continue
            if not seed:
                break
            uid = digest(encode(" ".join(seed["question"].split())))
            index += 1
            depth = seed.get("depth", 4)
            with self.store.transaction():
                self.sql("UPDATE pool_control SET cursor=?", (index,))
                if self.sql("SELECT 1 FROM pool_jobs WHERE uid=?", (uid,)).fetchone():
                    continue
                self.sql(
                    "INSERT INTO pool_jobs(uid,seed,depth,stage,state,changed)"
                    " VALUES(?,?,?,'thinker','waiting',?)",
                    (uid, _json(seed), depth, time.time()),
                )
            return True
        self.note = "等待新的可用前提或复审反馈"
        self.next_seed = time.monotonic() + 120
        return False

    def _prepare(self, row):
        if row["prompt"]:
            return _body(row["prompt"])
        existing = []
        if row["stage"] == "screen":
            existing = [
                r[0]
                for r in self.sql(
                    "SELECT goal FROM pool_jobs WHERE goal IS NOT NULL AND uid<>? "
                    "ORDER BY changed DESC LIMIT 6",
                    (row["uid"],),
                )
            ]
        return self.topics.prompt(
            TASK[row["stage"]],
            _body(row["seed"]),
            proposal=_body(row["proposal"]),
            previous=_body(row["previous"]),
            step=row["step"],
            depth=row["depth"],
            existing=existing,
        )

    def _start(self, row):
        key = row["grant_key"]
        if key and time.time() + self.billing.RATE.timeout >= self.billing.expires(key):
            self._mark(row, "failed", "expired")
            return
        try:
            prompt = self._prepare(row)
        except ValueError:
            self._mark(row, "failed", "invalid_input")
            return
        if not key:
            if row["stage"] != "thinker":
                raise ValueError("missing grant")
            seed = _body(row["seed"])
            key = self.billing.activate(
                row["uid"],
                seed["question"],
                seed["connection"],
                seed["stop"],
                row["depth"],
                basis=seed["basis"],
            )
        self.sql(
            "UPDATE pool_jobs SET grant_key=?,prompt=?,state='busy',changed=? WHERE uid=?",
            (key, _json(prompt), time.time(), row["uid"]),
        )
        job = self.sql("SELECT * FROM pool_jobs WHERE uid=?", (row["uid"],)).fetchone()
        future = self.workers[ROLES[row["stage"]]].submit(
            self.billing.call, key, _op(job), prompt
        )
        self.pending[future] = job

    def _pick(self, role):
        where = {
            "thinker": "stage='thinker'",
            "researcher": "stage='research'",
            "reviewer": "stage IN ('review','screen')",
        }[role]
        order = "changed,uid"
        if role == "researcher":
            order = "(step>1) DESC, priority DESC, changed, uid"
        return self.sql(
            f"SELECT * FROM pool_jobs WHERE state='waiting' AND {where} "
            f"ORDER BY {order} LIMIT 1"
        ).fetchone()

    def tick(self, *, paused=False, legacy=None):
        self.harvest()
        counts = _counts(self.store.db)
        if any(s == "held" for s, _ in counts):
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
        # Count unreviewed work against high water too.
        ready = counts["waiting", "research"]
        filling = self.sql("SELECT filling FROM pool_control").fetchone()[0]
        if ready >= self.high or ready < self.low:
            filling = ready < self.low
            self.sql("UPDATE pool_control SET filling=?", (int(filling),))
        stock = ready + sum(
            n
            for (s, k), n in counts.items()
            if s in ("waiting", "busy") and k in ("thinker", "screen")
        )
        if time.monotonic() >= self.next_seed:
            self.note = ""
        active = Counter(ROLES[r["stage"]] for r in self.pending.values())
        active.update(legacy or {})
        for role in ("reviewer", "researcher", "thinker"):
            for _ in range(self.limits[role] - active[role]):
                row = self._pick(role)
                if (
                    row is None
                    and role == "thinker"
                    and filling
                    and stock < self.high
                    and self._seed()
                ):
                    stock += 1
                    row = self._pick(role)
                if row is None:
                    break
                self._start(row)
        reason = self.note
        if legacy and any(legacy.values()):
            reason = "旧批在途按角色占位，结清后自动补入新题"
        self.heartbeat("running", reason)

    def close(self):
        self.heartbeat("paused", "正在停止派发并收取在途回执")
        for pool in self.workers.values():
            pool.shutdown(wait=True)
        self.harvest()
        self.heartbeat("stopped", "服务已停止")
        self.store.db.close()


def legacy_seats():
    """Drain the last shared pool without changing its leases or frozen code."""
    from tools import hypothesis_pool, hypothesis_status

    if not any(
        hypothesis_pool._owner(p) is not None
        for p in (shift.LAB / "hypothesis-pool").glob("seat-*")
    ):
        return {}
    old = hypothesis_status.read()
    roles = old["roles"]
    if old["live"] is None or old["held"] or old["ready"]:
        return LIMITS
    return {
        "thinker": roles["thinker_draft"],
        "researcher": roles["research_draft"],
        "reviewer": roles["thinker_audit"] + roles["research_audit"],
    }


def cutover(root):
    """Serialize ownership transfer with the legacy registration transaction."""
    import funding
    from tools import separation_agenda as agenda

    with (shift.LAB / "funding" / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        marker = root / "primary.json"
        if marker.exists():
            if funding.read(marker) != {"version": 1}:
                raise PermissionError("invalid three-pool ownership")
            return
        if (
            tuple(agenda.registered()) != agenda.REGISTERED
            or not (shift.LAB / agenda.CURRENT.pointer).exists()
        ):
            raise PermissionError("legacy handoff in progress")
        funding.save(marker, {"version": 1})


def serve():
    from tools import pool_billing, pool_topics

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    root = home()
    with exclusive(root):
        cutover(root)
        scheduler = Scheduler(root, pool_billing, pool_topics)
        try:
            while not stop.is_set():
                try:
                    scheduler.tick(
                        paused=os.path.lexists(root / "PAUSE"), legacy=legacy_seats()
                    )
                except (OSError, ValueError, sqlite3.Error) as exc:
                    logging.getLogger(__name__).error(
                        "dispatch suspended: %s", type(exc).__name__
                    )
                    scheduler.heartbeat("paused", "输入、签批或账本异常，等待复查")
                    stop.wait(20)
                    continue
                if scheduler.pending:
                    wait(scheduler.pending, timeout=2, return_when=FIRST_COMPLETED)
                else:
                    stop.wait(5)
        finally:
            scheduler.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--serve", action="store_true", help="enable real per-invoice dispatch"
    )
    args = parser.parse_args()
    if args.serve:
        os.umask(0o077)
        serve()
    else:
        print(_json(snapshot()))


if __name__ == "__main__":
    main()
