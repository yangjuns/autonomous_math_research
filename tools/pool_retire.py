"""Owner-only retirement of a stopped pool invoice. Default is read-only.

A terminal rejection, incomplete usage or acknowledged stream loss does not
establish a price. Preserve the full original reservation permanently.
"""

import argparse
import fcntl
import json
import os
import sqlite3
import time
from contextlib import ExitStack, closing

from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import pool_billing as bill
from tools import research_pools as pools
from tools import english_topics, screen_billing
from tools import separation_status as status


def _check(ok):
    if not ok:
        raise PermissionError("unverified pool retirement")


def _terminal(folder, op, result, trace):
    _check(
        trace["status"] == 200
        and trace["trace"][-1] == [trace["ms"], trace["state"]]
        and trace["sent_ms"] <= trace["headers_ms"] <= trace["ms"]
        and not {"param", "usage"}.intersection(trace)
    )
    if trace["terminal"] == "error":
        _check(
            status._refusal_digest(folder, op) == digest(encode(trace))
            and result
            == {"error": "unverified response", "error_code": "invalid_prompt"}
        )
        return "invalid_prompt"
    _check(
        trace["terminal"] == "response.incomplete"
        and trace["reason"] == "usage"
        and trace["state"] == "connection_or_protocol_error"
        and trace["incomplete_reason"] == "max_output_tokens"
        and not {"error_code", "prompt_refusal"}.intersection(trace)
        and result == {"error": "unverified response"}
    )
    return "unverified_usage"


def _stream_loss(result, trace):
    """A provider-acknowledged first question whose local stream ended.

    No assertion about remote completion. Never release funds or resume it.
    The owner must inspect and confirm this exact ledger cut while stopped.
    """
    _check(
        result == {"error": "transport"}
        and trace["status"] == 200
        and trace["state"] == "connection_or_protocol_error"
        and trace["reason"] == "eof"
        and not {"terminal", "usage", "incomplete_reason", "error_code",
                 "prompt_refusal", "param"}.intersection(trace)
        and trace["sent_ms"] <= trace["headers_ms"] <= trace["response.created"]
        <= trace["response.in_progress"] <= trace["last_event_ms"]
        <= trace["last_byte_ms"] <= trace["ms"]
        and trace["trace"] == [
            [0, "connecting"], [trace["sent_ms"], "sent"],
            [trace["headers_ms"], "headers"],
            [trace["response.created"], "response.created"],
            [trace["response.in_progress"], "response.in_progress"],
            [trace["ms"], trace["state"]],
        ]
    )
    return "stream_lost"


def _inspect(db, job, ledger, plan, now):
    uid, key = job["uid"], job["grant_key"]
    root, folder = ledger.root, ledger.root.parent
    read = status._read
    decision = ledger.read(ledger.claim(bill.GRANT)["spec"])
    start = decision["time"]
    # Only a first question or the review of its decisive paid answer.
    # Never classify an interrupted POST as a terminal provider refusal.
    review = job["stage"] == "review"
    stages = ("thinker", "screen", "research1") + (("review",) if review else ())
    _check(
        job["state"] == "held"
        and job["reason"] == "unknown_settlement"
        and job["stage"] in ("research", "review")
        and job["step"] == 1
        and (job["previous"] is not None) == review
        and plan["uid"] == uid
        and plan["depth"] == job["depth"]
        and plan["bound"] == bill.RATE.bound
        and screen_billing.rate_for(plan, "research1") == bill.RATE
        and plan["start"] <= start < plan["expires"]
        and status._funded(key, plan)
        and read(bill._pointer(uid)) == key
        and read(root / "budget.json") == bill._caps(plan)
        and read(folder / "decision.json")
        == decision
        == bill._decision(plan, key, start)
    )
    seed = parse(job["seed"])
    _check(
        uid == digest(encode(" ".join(seed["question"].split())))
        and all(
            seed[k] == plan["proof_scope"][k]
            for k in ("question", "connection", "stop")
        )
        and plan["seed_basis"] == seed["basis"]
    )
    calls = {
        stage: (parse(prompt), parse(result))
        for stage, prompt, result in db.execute(
            "SELECT operation_stage,request,result FROM pool_calls WHERE uid=?", (uid,)
        )
    }
    _check(set(calls) == set(stages[:-1]))
    proposal = parse(job["proposal"])
    english = plan.get("language") == "en"
    topics = english_topics if english else bill.pool_topics
    research = topics.prompt(
        "researcher", seed, proposal=proposal, depth=job["depth"], step=1
    )
    if review:
        draft = parse(job["previous"])
        _check(
            calls["research1"][0] == research
            and calls["research1"][1]["answer"] == draft
            and topics.validate("researcher", draft, proposal=proposal)["decisive"]
        )
        expected = topics.prompt("reviewer", seed, proposal=proposal, previous=draft)
    else:
        expected = research
    _check(
        calls["thinker"][1]["answer"] == proposal == calls["screen"][0]["proposal"]
        and topics.validate("screen", calls["screen"][1]["answer"], proposal=proposal)[
            "accepted"
        ]
        and parse(job["prompt"]) == expected
    )
    calls[stages[-1]] = (expected, None)
    sql = ledger.sql
    for table, n in (
        ("cohort_leases", 0),
        ("cohort_throttle", 0),
        ("history", 2 * len(stages)),
        ("model_calls", len(stages)),
        ("research_attempts", len(stages)),
    ):
        _check(sql(f"SELECT count(*) FROM {table}").fetchone()[0] == n)
    _check(
        sql("SELECT paused FROM control").fetchone()[0] == 0
        and tuple(sql("SELECT lease,expiry FROM workflow").fetchone()) == (None, None)
    )
    records, paid = [], 0
    for turn, stage in enumerate(stages, 1):
        prompt, reply = calls[stage]
        op = bill._operation(key, stage)
        rate = screen_billing.rate_for(plan, stage)
        proof = {
            "grant": key,
            "request_sha256": digest(
                screen_billing.request_body(prompt, rate, english=english)
            ),
        }
        row = sql("SELECT * FROM model_calls WHERE id=?", (op,)).fetchone()
        first, last = sql(
            "SELECT * FROM history WHERE attempt=? ORDER BY seq", (op,)
        ).fetchall()
        attempt = sql(
            "SELECT * FROM research_attempts WHERE operation=?", (op,)
        ).fetchone()
        result = ledger.read(row["result"])
        _check(
            row["bound"] == rate.bound
            and ledger.read(row["inputs"]) == proof
            and first["outcome"] == "started"
            and last["evidence"] == row["result"]
            and first["inputs"] == last["inputs"] == row["inputs"]
            and first["job"] == last["job"] == op
            and first["actor"] == last["actor"] == rate.model
            and first["direction"] == last["direction"] == "research " + attempt["plan"]
            and attempt["turn"] == turn
            and attempt["attempt"] == 1
            and attempt["role"] == "independent"
            and attempt["max_tokens"] == rate.max_tokens
            and start <= first["at"] <= row["settled"] <= last["at"] <= now
            and first["at"] < plan["expires"]
        )
        start = last["at"]
        trace = read(folder / "timing" / op)
        sent, end, live = status._timing(folder, op, first["at"], row["settled"])
        _check(
            sent is not None
            and live is None
            and sent <= end <= row["settled"]
            and end == trace["at"] + trace["ms"] / 1000
        )
        records.append(
            [dict(row), dict(first), dict(last), dict(attempt), digest(encode(trace))]
        )
        if reply is not None:
            _check(
                not row["breach"]
                and row["cost"] is not None
                and last["outcome"] == "success"
                and trace["status"] == 200
                and trace["state"] == trace["terminal"] == "response.completed"
                and reply["state"] == "done"
                and screen_billing.read_receipt(
                    ledger, op, proof, rate, english=english
                )
                == reply
            )
            if rate == bill.RATE:
                status._priced(result, row)
            else:
                screen_billing.check_price(result["usage"], row["cost"])
            paid += row["cost"]
    _check(
        row["cost"] is None
        and row["breach"] == 1
        and paid + row["bound"] <= plan["cap"]
    )
    if last["outcome"] == "transport":
        _check(not review)
        reason = _stream_loss(result, trace)
    else:
        _check(last["outcome"] == "unverified response")
        reason = _terminal(folder, op, result, trace)
    if review:
        _check(reason == "invalid_prompt")
    summary = {
        "uid": uid,
        "key": key,
        "operation": op,
        "reason": reason,
        "spent_nusd": paid,
        "retained_nusd": row["bound"],
        "allow_resume": False,
        "receipt": digest(encode(decision)),
        "trace": digest(encode(trace)),
        "evidence": digest(encode([dict(job), records])),
    }
    return dict(summary, confirmation=digest(encode(summary)))


def preview():
    with status.review_integrity._ledger(pools.home()) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        for job in db.execute(
            "SELECT * FROM pool_jobs WHERE state='held' ORDER BY uid"
        ):
            try:
                _, root, plan = bill._trial(job["grant_key"], "research1")
                ledger = bill._Reader(root)
                with closing(ledger.db):
                    ledger.sql("BEGIN")
                    yield _inspect(db, job, ledger, plan, time.time())
            except bill.ERRORS:
                yield {"uid": job["uid"], "state": "blocked"}


def retire(uid, expected):
    _check(bill.api.ID.fullmatch(uid) and bill.api.ID.fullmatch(expected))
    root, grants = pools.home(), shift.LAB / "funding"
    with ExitStack() as stack:

        def lock(path):
            _check(path.resolve() == path and path.is_file())
            f = stack.enter_context(path.open("rb"))
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _check(os.path.samefile(path, f.fileno()))

        def guard(path):
            _check(path.resolve() == path and path.is_file())
            db = stack.enter_context(
                closing(
                    sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=0)
                )
            )
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            return db

        lock(root / "scheduler.lock")
        lock(grants / "lock")
        db = guard(root / "lab.db")
        _check(
            db.execute("SELECT state FROM pool_control").fetchone()[0] == "stopped"
            and not db.execute("SELECT 1 FROM pool_jobs WHERE state='busy'").fetchone()
        )
        job = db.execute(
            "SELECT * FROM pool_jobs WHERE uid=? AND state='held'", (uid,)
        ).fetchone()
        _check(job)
        key = job["grant_key"]
        folder, trial, plan = bill._trial(key, "research1")
        lock(folder / "pool.lock")
        # Also exclude manual reconciliation. No writes to the invoice DB.
        guard(trial / "lab.db")
        ledger = bill._Reader(trial)
        stack.enter_context(closing(ledger.db))
        ledger.sql("BEGIN")
        now = time.time()
        summary = _inspect(db, job, ledger, plan, now)
        _check(summary["confirmation"] == expected)
        directory = grants / "retired-studies"
        directory.mkdir(mode=0o700, exist_ok=True)
        _check(directory.resolve() == directory)
        marker = directory / key
        record = {"decision": "retire_pool", "evidence": summary}
        # The marker blocks dispatch even if interrupted before queue commit.
        if os.path.lexists(marker):
            old = status._read(marker)
            _check(0 < old["at"] <= now and old == dict(record, at=old["at"]))
        else:
            with marker.open("xb") as out:
                out.write(encode(dict(record, at=now)))
                out.flush()
                os.fsync(out.fileno())
            fd = os.open(directory, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        _check(
            db.execute(
                "UPDATE pool_jobs SET state='failed',reason=?,changed=? WHERE uid=? AND state='held'",
                ("retired_unsettled_" + summary["reason"], now, uid),
            ).rowcount
            == 1
        )
        db.commit()
        return summary


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retire", nargs=2, metavar=("UID", "CONFIRMATION"))
    args = parser.parse_args()
    if args.retire:
        print(json.dumps(retire(*args.retire), sort_keys=True))
    else:
        print(json.dumps(list(preview()), indent=2, sort_keys=True))
