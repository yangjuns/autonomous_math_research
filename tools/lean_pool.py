"""Durable Reviewer -> formalize -> cloud Lean -> semantic audit -> knowledge."""

import argparse
import json
import logging
import os
import re
import signal
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import funding
from lab import shift
from lab.providers import parse
from lab.store import Store, digest, encode
from tools import english_topics, pool_papers, pool_topics, research_pools, review_integrity

LIMIT = 2
SHA = re.compile("[0-9a-f]{64}")
ERRORS = (
    ValueError,
    OSError,
    sqlite3.Error,
    TypeError,
    LookupError,
    RuntimeError,
    OverflowError,
    AttributeError,
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS lean_jobs(
 uid TEXT PRIMARY KEY, original TEXT NOT NULL, grant_key TEXT UNIQUE,
 stage TEXT NOT NULL, state TEXT NOT NULL, prompt TEXT, fragment TEXT,
 receipt TEXT, evidence TEXT UNIQUE, changed REAL NOT NULL, reason TEXT, retry REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS lean_calls(
 uid TEXT REFERENCES lean_jobs(uid), stage TEXT, request TEXT NOT NULL,
 result TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(uid,stage));
CREATE TABLE IF NOT EXISTS lean_control(
 id INTEGER PRIMARY KEY CHECK(id=1), updated REAL DEFAULT 0,
 state TEXT DEFAULT 'offline', reason TEXT DEFAULT '');
INSERT OR IGNORE INTO lean_control(id) VALUES(1);
"""


def home():
    return shift.LAB / "lean-pool"


def _check(condition):
    if not condition:
        raise ValueError("inconsistent Lean evidence")


def _text(value):
    return encode(value).decode()


def snapshot(root=None):
    root = Path(root or home())
    data = {
        "state": "offline",
        "updated": 0,
        "reason": "",
        "limit": LIMIT,
        "active": 0,
        "queue": {"formalize": 0, "cloud": 0, "audit": 0},
        "totals": {"verified": 0, "failed": 0, "held": 0},
    }
    if not (root / "lab.db").is_file():
        return data
    try:
        with review_integrity._ledger(root) as db:
            db.execute("BEGIN")
            updated, state, reason = db.execute(
                "SELECT updated,state,reason FROM lean_control"
            ).fetchone()
            if state in ("running", "paused") and not -5 <= time.time() - updated <= 60:
                state, reason = "stale", "Lean 调度心跳过期"
            data.update(state=state, updated=updated, reason=reason)
            for stage, status, n in db.execute(
                "SELECT stage,state,count(*) FROM lean_jobs GROUP BY 1,2"
            ):
                if status == "busy":
                    data["active"] += n
                elif status == "waiting":
                    data["queue"][stage] += n
                else:
                    data["totals"][status] += n
    except ERRORS:
        data.update(state="stale", reason="无法读取 Lean 队列")
    return data


def _packet(row):
    dossier = pool_papers.dossier(row["uid"])
    _check(
        dossier["uid"] == row["uid"] and dossier["evidence_sha256"] == row["original"]
    )
    return dossier


def _settled(db, row, dossier, stage, source=None):
    from tools import lean_pool_billing as billing
    from tools import lean_pool_content as content

    request, raw = db.execute(
        "SELECT request,result FROM lean_calls WHERE uid=? AND stage=?",
        (row["uid"], stage),
    ).fetchone()
    prompt = content.prompt(stage, dossier, source=source)
    _check(parse(request) == prompt)
    receipt = billing.recover(row["grant_key"], stage, prompt)
    _check(receipt["state"] == "done" and encode(receipt) == encode(parse(raw)))
    return receipt


def _material(db, row, dossier):
    from tools import lean_pool_content as content

    key = row["grant_key"]
    _, plan = funding.load(shift.LAB / "funding", key)
    _check(
        plan["uid"] == row["uid"] and plan["dossier_sha256"] == digest(encode(dossier))
    )
    formal = _settled(db, row, dossier, "formalize")
    source = content.source(formal["answer"])
    _check(digest(source.encode()) == row["fragment"])
    evidence = digest(encode([row["original"], key, formal, row["fragment"]]))
    return {
        "uid": row["uid"],
        "source": source,
        "scope": dossier["scope"],
        "evidence": evidence,
        "grant": key,
    }


def cloud_material(uid):
    """Read-only. Remains reproducible after a terminal compiler or audit failure."""
    _check(SHA.fullmatch(uid))
    with review_integrity._ledger(home()) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        row = db.execute("SELECT * FROM lean_jobs WHERE uid=?", (uid,)).fetchone()
        _check(row and row["stage"] in ("cloud", "audit"))
        return _material(db, row, _packet(row))


def _compiled(row):
    from tools import lean_pool_cloud as cloud

    status = cloud.status(row["uid"])
    _check(
        status["state"] == "verified"
        and SHA.fullmatch(status["evidence"])
        and row["receipt"] == status["evidence"]
    )


def _entry(db, row):
    from tools import lean_pool_content as content

    _check(row["stage"] == "audit")
    dossier = _packet(row)
    material = _material(db, row, dossier)
    _compiled(row)
    audit = _settled(db, row, dossier, "audit", material["source"])
    _check(content.audit(audit["answer"]) is True)
    evidence = digest(encode([material["evidence"], row["receipt"], audit]))
    proposal = dossier["proposal"]["answer"]
    topics = english_topics if proposal["claim"] == "Conjecture proposed" else pool_topics
    goal = topics._proposal(proposal)["goal"]
    return {
        "uid": row["uid"],
        "goal": goal,
        "claim": dossier["research"][-1]["answer"]["claim"],
        "source": material["source"],
        "evidence": evidence,
        "verified_at": row["changed"],
        "scope": material["scope"],
    }


def verified():
    """Rebuild searchable entries from settled API calls and signed cloud receipts."""
    if not (home() / "lab.db").exists():
        return []
    entries = []
    with review_integrity._ledger(home()) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for row in db.execute(
            "SELECT * FROM lean_jobs WHERE state='verified' ORDER BY uid"
        ):
            try:
                entry = _entry(db, row)
                _check(entry["evidence"] == row["evidence"])
                entries.append(entry)
            except ERRORS:
                logging.getLogger(__name__).warning(
                    "Lean entry quarantined %s", row["uid"][:10]
                )
    return entries


class Scheduler:
    """Single writer. The independent cloud dispatcher polls registered work."""

    def __init__(self):
        from tools import lean_pool_billing, lean_pool_cloud, lean_pool_content

        self.billing, self.cloud, self.content = (
            lean_pool_billing,
            lean_pool_cloud,
            lean_pool_content,
        )
        self.store = Store(home())
        self.sql = self.store.sql
        self.store.db.executescript(SCHEMA)
        self.workers = ThreadPoolExecutor(max_workers=LIMIT, thread_name_prefix="lean")
        self.pending = {}
        self.next_scan = 0
        self.incomplete = False
        self.recover()

    def heartbeat(self, state, reason=""):
        self.sql(
            "UPDATE lean_control SET updated=?,state=?,reason=?",
            (time.time(), state, reason),
        )

    def ingest(self):
        # Same receipt evidence as the private inbox. No editorial scan required.
        with review_integrity._ledger(research_pools.home()) as db:
            ids = db.execute(
                "SELECT uid FROM pool_jobs WHERE state='accepted' ORDER BY changed"
            ).fetchall()
        self.incomplete = False
        for (uid,) in ids:
            if self.sql("SELECT 1 FROM lean_jobs WHERE uid=?", (uid,)).fetchone():
                continue
            try:
                packet = pool_papers.dossier(uid)
                self.sql(
                    "INSERT INTO lean_jobs(uid,original,stage,state,changed) VALUES(?,?,'formalize','waiting',?)",
                    (uid, packet["evidence_sha256"], time.time()),
                )
            except ERRORS:
                self.incomplete = True
        self.next_scan = time.monotonic() + 10

    def mark(self, row, state, reason, delay=0):
        now = time.time()
        self.sql(
            "UPDATE lean_jobs SET state=?,reason=?,changed=?,retry=? WHERE uid=?",
            (state, reason, now, now + delay, row["uid"]),
        )

    def recover(self):
        for row in self.sql(
            "SELECT * FROM lean_jobs WHERE state IN ('busy','held')"
        ).fetchall():
            self.finish(
                row,
                self.billing.recover(
                    row["grant_key"], row["stage"], parse(row["prompt"])
                ),
            )

    def finish(self, row, result):
        stage, uid = row["stage"], row["uid"]
        if result["state"] == "blocked":
            result = self.billing.recover(row["grant_key"], stage, parse(row["prompt"]))
        if result["state"] == "unsent" and row["state"] == "busy":
            return self.mark(row, "waiting", "confirmed_unsent", 60)
        if result["state"] not in ("done", "failed"):
            return self.mark(row, "held", "unknown_settlement")
        with self.store.transaction():
            self.sql(
                "INSERT INTO lean_calls VALUES(?,?,?,?,?)",
                (uid, stage, row["prompt"], _text(result), time.time()),
            )
            if result["state"] == "failed":
                return self.mark(row, "failed", "incomplete_or_invalid_reply")
            try:
                if stage == "formalize":
                    source = self.content.source(result["answer"])
                    self.sql(
                        """UPDATE lean_jobs SET stage='cloud',state='waiting',prompt=NULL,
                              fragment=?,changed=?,reason=NULL,retry=0 WHERE uid=?""",
                        (digest(source.encode()), time.time(), uid),
                    )
                elif not self.content.audit(result["answer"]):
                    self.mark(row, "failed", "semantic_review")
                else:
                    entry = _entry(self.store.db, row)
                    self.sql(
                        """UPDATE lean_jobs SET state='verified',evidence=?,changed=?,
                                reason=NULL WHERE uid=?""",
                        (entry["evidence"], time.time(), uid),
                    )
            except ERRORS as exc:
                logging.getLogger(__name__).warning(
                    "Lean evidence rejected %s %s", uid[:10], type(exc).__name__
                )
                self.mark(
                    row,
                    "failed",
                    "invalid_source" if stage == "formalize" else "invalid_evidence",
                )

    def harvest(self):
        for future, row in list(self.pending.items()):
            if not future.done():
                continue
            del self.pending[future]
            try:
                result = future.result()
            except Exception:
                logging.getLogger(__name__).exception(
                    "Lean worker interrupted %s", row["uid"][:10]
                )
                result = {"state": "blocked"}
            self.finish(row, result)

    def poll_cloud(self, row, dispatch):
        uid = row["uid"]
        status = self.cloud.status(uid)
        if status.get("reason") == "unregistered" and dispatch:
            cloud_material(uid)
            status = self.cloud.submit(uid)
        if status["state"] == "verified":
            _check(SHA.fullmatch(status["evidence"]))
            self.sql(
                """UPDATE lean_jobs SET stage='audit',receipt=?,changed=?,retry=0,
                      reason=NULL WHERE uid=?""",
                (status["evidence"], time.time(), uid),
            )
        elif status["state"] == "failed":
            self.mark(row, "failed", "cloud_failure")
        else:
            self.mark(row, "waiting", "cloud_pending", 10)
        return status["state"] == "blocked"

    def start(self, row):
        uid, key, stage = row["uid"], row["grant_key"], row["stage"]
        if key and time.time() + self.billing.RATE.timeout >= self.billing.expires(key):
            return self.mark(row, "failed", "expired")
        packet = _packet(row)
        source = None
        if stage == "audit":
            _compiled(row)
            source = _material(self.store.db, row, packet)["source"]
        try:
            prompt = self.content.prompt(stage, packet, source=source)
        except ValueError:
            return self.mark(row, "failed", "invalid_input")
        if row["prompt"]:
            _check(parse(row["prompt"]) == prompt)
        if not key:
            _check(stage == "formalize")
            key = self.billing.activate(uid, packet)
        self.sql(
            "UPDATE lean_jobs SET state='busy',grant_key=?,prompt=?,changed=? WHERE uid=?",
            (key, _text(prompt), time.time(), uid),
        )
        job = self.sql("SELECT * FROM lean_jobs WHERE uid=?", (uid,)).fetchone()
        self.pending[self.workers.submit(self.billing.call, key, stage, prompt)] = job

    def tick(self):
        self.harvest()
        if time.monotonic() >= self.next_scan:
            self.ingest()
        paused = os.path.lexists(home() / "PAUSE") or not self.billing.ready()
        held = self.sql("SELECT 1 FROM lean_jobs WHERE state='held' LIMIT 1").fetchone()
        reason = "部分复审回执缺失，未接收该题" if self.incomplete else ""
        for row in self.sql(
            "SELECT * FROM lean_jobs WHERE state='waiting' AND stage='cloud' AND retry<=?",
            (time.time(),),
        ).fetchall():
            try:
                if self.poll_cloud(row, not (paused or held)):
                    reason = "有云端工单待核清"
            except ERRORS:
                self.mark(row, "waiting", "cloud_check", 60)
                reason = "云端工单或源码待核对"
        if held or paused:
            return self.heartbeat(
                "paused",
                "有待结算请求" if held else "暂停标记、预算或授权时限阻止新派发",
            )
        rows = self.sql(
            """SELECT * FROM lean_jobs WHERE state='waiting' AND stage!='cloud'
                         AND retry<=? ORDER BY stage='audit' DESC,changed LIMIT ?""",
            (time.time(), LIMIT - len(self.pending)),
        ).fetchall()
        for row in rows:
            try:
                self.start(row)
            except ERRORS as exc:
                logging.getLogger(__name__).warning(
                    "Lean dispatch deferred %s %s", row["uid"][:10], type(exc).__name__
                )
                self.mark(row, "waiting", "check_approval", 60)
                reason = "签批或输入待核对"
        self.heartbeat("running", reason)

    def close(self):
        self.workers.shutdown(wait=True)
        self.harvest()
        self.heartbeat("offline")
        self.store.db.close()


def serve():
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    with research_pools.exclusive(home()):
        scheduler = Scheduler()
        try:
            while not stop.is_set():
                try:
                    scheduler.tick()
                except ERRORS as exc:
                    logging.getLogger(__name__).error(
                        "Lean dispatch paused %s", type(exc).__name__
                    )
                    scheduler.heartbeat("paused", "调度或账本待检查")
                stop.wait(3)
        finally:
            scheduler.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--serve", action="store_true", help="enable real approved work"
    )
    if parser.parse_args().serve:
        serve()
    else:
        print(json.dumps(snapshot(), ensure_ascii=False, sort_keys=True))
