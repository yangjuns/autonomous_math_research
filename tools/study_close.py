"""Permanently stop reviewed orders without releasing their reservations.

The original rejection path admits only a verified provider rejection.
Separate manual decisions pin an incomplete response and a stream that ended
without any provider terminal event. Neither certifies unknown costs.
"""
import fcntl
import os
import time

from lab import shift
from lab.store import digest, encode
from tools import separation_status as status

POOL_ADMISSION = None
RETIRED = shift.LAB / "funding" / "retired-studies"


def _check(ok):
    if not ok:
        raise PermissionError("no verified terminal rejection")


def _evidence(pointer, key, now):
    _check(pointer.name in status.INDEPENDENT_POINTERS and status._read(pointer) == key)
    folder, plan, decision = status._approval(pointer, key, now)
    report = status._report(pointer, key, now)
    _check(report["state"] == "stopped" and report["active"] == 0 and report["held"] == 1
           and status._funded(key, plan))
    rows, paused, _, _ = status._ledger(folder, decision)
    _check(not paused and len(rows) == len(report["calls"]) and len(rows) > 0)
    with status.review_integrity._ledger(folder) as db:
        _check(not db.execute('SELECT 1 FROM cohort_leases LIMIT 1').fetchone()
               and not db.execute('SELECT 1 FROM cohort_throttle LIMIT 1').fetchone())
    _check(not status.study._stopped())
    sent = []
    rejected, paid, truncated = [], 0, 0
    evidence = []
    for op, row in sorted(rows.items()):
        _check(row["assigned"] and row["matched"] and row["terminal"] and row["result"]
               and row["result"] == row["evidence"] and row["finished"] <= now
               and row["settled"] is not None and row["expiry"] is None and row["cohort"] is None
               and row["plan"] is None and row["bound"] == plan["bound"])
        transmission, _, _ = status._timing(folder.parent, op, row["start"], row["settled"])
        _check(transmission is not None)
        sent.append(transmission)
        evidence.append([op, row["inputs"], row["result"], row["settled"], row["cost"]])
        if row["cost"] is not None:
            if row["outcome"] == "invalid answer":
                status._invalid_answer(folder, row)
                trace = status._read(folder.parent / "timing" / op)
                response = status.analysis_status._object(folder, row["result"])
                _check(trace["status"] == 200 and trace["state"] == trace["terminal"] == "response.incomplete"
                       and trace["incomplete_reason"] == "max_output_tokens"
                       and response["usage"]["output_tokens"] == status.RATE.max_tokens)
                truncated += 1
            else:
                _check(not row["breach"] and row["outcome"] == "success" and status._answer(folder, row))
            paid += row["cost"]
            continue
        response = status.analysis_status._object(folder,row["result"])
        trace = status._read(folder.parent / "timing" / op)
        _check(row["breach"] and row["outcome"] == "unverified response"
               and response.get("error_code") == "invalid_prompt"
               and response.get("error") == row["outcome"]
               and trace["status"] == 200 and trace["reason"] == "provider"
               and trace["state"] == trace["terminal"] == "error"
               and trace["error_code"] == "invalid_prompt")
        rejected.append([op, row["bound"], digest(encode(trace))])
    _check(truncated == report["failed"] and len(rejected) == 1 and paid + rejected[0][1] <= decision["cap"]
           and round(report["spent"] * 1e9) == paid
           and round(report["reserved"] * 1e9) == rejected[0][1])
    _check(max(sent) <= rows[rejected[0][0]]["settled"])
    return dict(key=key, receipt=digest(encode(decision)), evidence=digest(encode(evidence)),
                dispatched=len(rows), reviews=report["reviews"], spent_nusd=paid,
                rejected=rejected, retained_nusd=rejected[0][1], allow_resume=False)


# One manually reviewed terminal trace. This never classifies a new failure.
_USAGE_POINTER = "separation-pursuit-x10-y4-comparison.json"
_USAGE_KEY = "fe605c5522be19547ecff199a41d4eec0e063578483082fbde922a584212841c"
_USAGE_OP = "f6735c3667a7a8efa93d021bac1c2e5ae7dc3e41b71e86f438412e3bf1188972"
_USAGE_DECISION = "2087648c553af115e610e48e7899338f98323394e649a8ab4ae3c7d9542417a7"
_USAGE_TRACE = "dcb5ca741c4877d444837e6ed1ceecf6843a602a740f5ca46b760c6c029eb4f9"
_USAGE_CUT = "536b06b95ab719e7c4ca5a93f7a086b7206ec5818be5a24e57b49689203f1adb"


# Independent review in docs/THINKER_BILLING.md. A local EOF gives no
# evidence of remote completion, cancellation, usage or a final charge.
_EOF_POINTER = "separation-pursuit-x10-y4-frege-questions.json"
_EOF_KEY = "b59570189828bbbcedbfc515b4ec29214b918e0ee72a46133ff238ad31548580"
_EOF_OP = "70169605dd8177927cca4dfddbdc0da320de3fa92e5198f0182954a1d5d4d532"
_EOF_DECISION = "fae61581b14eb6da520e4fd737eb42a15f6d18279946f2fad96ce12625fa16e2"
_EOF_TRACE = "85003edb650a58a0fdb3ebf95e489fe1635f0eb42b590fffefe33fb8dbf435f6"
_EOF_CUT = "44982676dcfe130c6e8011645bb2ae0113551afa95c3de90eac115fce3136af8"


def _usage_check(ok):
    if not ok:
        raise PermissionError("unverified study reservation")


def _usage_evidence(pointer, key, now):
    """Inspect the original immutable order. A terminal event does not settle its price."""
    _usage_check(pointer == shift.LAB / _USAGE_POINTER and key == _USAGE_KEY
                 and status._read(pointer) == key)
    return _pinned_evidence(pointer, key, now, eof=False)


def _eof_evidence(pointer, key, now):
    """Read the named five-call cut. Never classify another interrupted stream."""
    _usage_check(pointer == shift.LAB / _EOF_POINTER and key == _EOF_KEY
                 and status._read(pointer) == key)
    return _pinned_evidence(pointer, key, now, eof=True)


def _pinned_evidence(pointer, key, now, *, eof):
    _usage_check(not status.study._stopped())
    if eof:
        receipt, held, timing_hash, cut = _EOF_DECISION, _EOF_OP, _EOF_TRACE, _EOF_CUT
        index, count = 8, 5
    else:
        receipt, held, timing_hash, cut = _USAGE_DECISION, _USAGE_OP, _USAGE_TRACE, _USAGE_CUT
        index, count = 17, 29
    root, plan, decision = status._approval(pointer, key, now)
    _usage_check(digest(encode(decision)) == receipt
                 and digest(encode([status.grant.GRANT, plan["questions"][index], "draft"])) == held
                 and plan["rejection_policy"] == status.grant.ISOLATION and status._funded(key, plan))
    with status.review_integrity._ledger(root) as db:
        version = db.execute("PRAGMA data_version").fetchone()
        rows, paused, _, _ = status._ledger(root, decision)
        report = status._report(pointer, key, now, cadence=True)
        _usage_check(not paused and report["state"] == "stopped" and report["held"] == 1
                     and not any(report[k] for k in ("active", "rejected", "skipped", "inadmissible"))
                     and len(rows) == len(report["calls"]) == count and held in rows
                     and all(call["confirmed_span"] for call in report["calls"]))
        if eof:
            _usage_check(plan["review_mode"] == "final" and report["total"] == 20
                         and report["drafts"] == report["reviews"] == report["intermediate"] == 0
                         and report["failed"] == 4 and len({row["inputs"] for row in rows.values()}) == 5
                         and set(rows) == {digest(encode([status.grant.GRANT, plan["questions"][i], "draft"]))
                                           for i in (0, 4, 8, 12, 16)})
        _usage_check(not db.execute("SELECT 1 FROM cohort_leases LIMIT 1").fetchone()
                     and not db.execute("SELECT 1 FROM cohort_throttle LIMIT 1").fetchone()
                     and db.execute("SELECT lease,expiry FROM workflow").fetchall() == [(None, None)]
                     and db.execute("SELECT count(*) FROM history").fetchone()[0] == 2 * len(rows)
                     and db.execute("SELECT count(*) FROM research_attempts").fetchone()[0] == len(rows))
        _usage_check(db.execute("PRAGMA data_version").fetchone() == version)

    timing = root.parent / "timing"
    _usage_check({f.name for f in timing.iterdir()} == set(rows))
    records, sent = [], []
    paid = truncated = 0
    for op, row in sorted(rows.items()):
        _usage_check(row["assigned"] and row["matched"] and row["terminal"] and row["result"]
                     and row["result"] == row["evidence"] and row["bound"] == plan["bound"]
                     and row["expiry"] is None and row["cohort"] is None and row["plan"] is None
                     and row["settled"] is not None and row["finished"] is not None
                     and row["start"] <= row["settled"] <= row["finished"] <= now)
        tx, last, live = status._timing(root.parent, op, row["start"], row["settled"])
        trace = status._read(timing / op)
        raw = (timing / op).read_bytes()
        _usage_check(tx is not None and tx <= last <= row["settled"] and live is None
                     and raw == encode(trace) and trace["status"] == 200
                     and last == trace["at"] + trace["ms"] / 1000
                     and trace["sent_ms"] <= trace["headers_ms"] <= trace["ms"]
                     and trace["trace"][-1] == [trace["ms"], trace["state"]]
                     and not {"param", "error_code", "prompt_refusal"}.intersection(trace))
        sent.append(tx)
        records.append([dict(row), digest(raw)])
        if op == held:
            _usage_check(digest(raw) == timing_hash and row["breach"] == 1 and row["cost"] is None
                         and status.analysis_status._object(root, row["result"]) == {"error": row["outcome"]}
                         and trace["state"] == "connection_or_protocol_error")
            if eof:
                _usage_check(row["outcome"] == "transport" and trace["reason"] == "eof"
                             and not {"terminal", "incomplete_reason", "usage"}.intersection(trace))
            else:
                _usage_check(row["outcome"] == "unverified response" and trace["reason"] == "usage"
                             and trace["terminal"] == "response.incomplete"
                             and trace["incomplete_reason"] == "max_output_tokens")
            cutoff = last
            continue
        _usage_check(row["breach"] == 0 and row["cost"] is not None and 0 < row["cost"] <= row["bound"]
                     and "reason" not in trace and trace["state"] == trace["terminal"])
        if row["outcome"] == "invalid answer":
            status._invalid_answer(root, row)
            result = status.analysis_status._object(root, row["result"])
            _usage_check(trace["state"] == "response.incomplete"
                         and trace["incomplete_reason"] == "max_output_tokens"
                         and result["usage"]["output_tokens"] == status.RATE.max_tokens)
            truncated += 1
        else:
            _usage_check(trace["state"] == "response.completed" and "incomplete_reason" not in trace
                         and status._answer(root, row))
        paid += row["cost"]

    # This tests recorded commitments only. The unresolved charge has no verified upper bound.
    _usage_check(max(sent) <= cutoff and digest(encode(records)) == cut
                 and truncated == report["failed"]
                 and report["drafts"] + report["reviews"] + truncated + 1 == len(rows)
                 and round(report["spent"] * 10**9) == paid
                 and round(report["reserved"] * 10**9) == plan["bound"] == 737280000
                 and paid + plan["bound"] <= decision["cap"]
                 and status._ledger(root, decision)[:2] == (rows, paused)
                 and status._approval(pointer, key, now) == (root, plan, decision)
                 and status._read(pointer) == key and status._funded(key, plan))
    if eof:
        _usage_check(paid == 2637888000 and truncated == 4 and decision["cap"] == 18750000000)
    return dict(key=key, receipt=receipt, evidence=cut, operation=held,
                trace=timing_hash, dispatched=len(rows), drafts=report["drafts"],
                reviews=report["reviews"], failed=truncated, held=1,
                last_finished=max(row["finished"] for row in rows.values()), spent_nusd=paid,
                retained_nusd=plan["bound"], cost_nusd=None, charge_verified=False,
                upper_bound_verified=False, allow_resume=False,
                **({"provider_terminal_observed": False} if eof else {}))


def checked_prior(pointer, now):
    """Return only for complete grants or a separately attested, permanently closed set."""
    key = status._read(pointer)
    eof = key == _EOF_KEY or pointer.name == _EOF_POINTER
    if eof or key == _USAGE_KEY or pointer.name == _USAGE_POINTER:
        if eof:
            evidence = _eof_evidence(pointer, key, now)
            from tools import hypothesis_pool as pool
            marker = pool.POOL / key
            ledger = shift.LAB / "funding" / key / pointer.with_suffix(".lock").name
            _usage_check(marker.is_file() and ledger.is_file() and pool._owner(marker) is None
                         and pool._owner(ledger) is None and marker.read_bytes() == pointer.name.encode("ascii"))
        else:
            evidence = _usage_evidence(pointer, key, now)
        action = "retire_eof" if eof else "retire_usage"
        path = RETIRED / key
        _usage_check(path.is_file())
        record = status._read(path)
        _usage_check(type(record["at"]) in (int, float) and evidence["last_finished"] <= record["at"] <= now
                     and path.read_bytes() == encode(dict(decision=action, at=record["at"],
                                                          evidence=evidence)))
        return
    r = status._report(pointer, key, now)
    terminal = (r["reviews"] + r.get("intermediate", 0) + r["failed"] + r["inadmissible"]
                + r.get("rejected", 0) + r.get("skipped", 0))
    if not (r["active"] or r["held"]) and terminal == r["total"]:
        return
    if POOL_ADMISSION is not None and not r["held"] and r["state"] in ("ready","active"):
        from tools.hypothesis_pool import live
        live(pointer, key, now, POOL_ADMISSION)
        return
    path = RETIRED / key
    if path.is_file():
        details = status._read(path)
        _check(details["evidence"] == _evidence(pointer,key,now)
               and details["decision"] == "retire" and 0 < details["at"] <= now)
        return
    raise PermissionError("preceding study lacks complete receipts")


def retire(key):
    """Owner action, limited to the current, named invoice. Never called by a timer."""
    pointer = status._pointer()
    _check(pointer is not None and status.astra_budget.ID.fullmatch(key))
    with (shift.LAB / "funding" / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _check(status._pointer() == pointer and status._read(pointer) == key)
        with (shift.LAB / "funding" / key / pointer.with_suffix(".lock").name).open("r") as ledger:
            fcntl.flock(ledger, fcntl.LOCK_EX)
            now = time.time()
            evidence = _evidence(pointer,key,now)
            RETIRED.mkdir(exist_ok=True,mode=0o700)
            _check(RETIRED.resolve() == RETIRED)
            with (RETIRED / key).open("xb") as out:
                out.write(encode(dict(decision="retire", at=now, evidence=evidence)))
                out.flush()
                os.fsync(out.fileno())
            return evidence


def retire_usage(key, operation, expected):
    """Manual permanent stop for the one pinned order. Never edit or release its reservation."""
    return _retire_pinned(key, operation, expected, eof=False)


def retire_eof(key, operation, expected):
    """Owner-only stop for the reviewed five drafts. No retry or financial settlement."""
    return _retire_pinned(key, operation, expected, eof=True)


def _retire_pinned(key, operation, expected, *, eof):
    from tools import hypothesis_pool as pool

    pinned = (_EOF_KEY, _EOF_OP, _EOF_CUT) if eof else (_USAGE_KEY, _USAGE_OP, _USAGE_CUT)
    _usage_check((key, operation, expected) == pinned)
    pointer = shift.LAB / (_EOF_POINTER if eof else _USAGE_POINTER)
    action = "retire_eof" if eof else "retire_usage"
    funding = shift.LAB / "funding"
    _usage_check(POOL_ADMISSION is None and status._pointer() == pointer
                 and status._read(pointer) == key)
    lock = funding / "lock"
    ledger = funding / key / pointer.with_suffix(".lock").name
    marker = pool.POOL / key
    _usage_check(all(p.resolve() == p and p.is_file() for p in (lock, ledger, marker)))
    with lock.open("rb") as global_guard, ledger.open("rb") as batch, marker.open("rb") as owner:
        for fd in (global_guard, batch, owner):
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _usage_check(owner.read() == pointer.name.encode("ascii") and status._pointer() == pointer
                     and not os.path.lexists(RETIRED / key))
        now = time.time()
        evidence = _eof_evidence(pointer, key, now) if eof else _usage_evidence(pointer, key, now)
        _usage_check(all(os.path.samefile(path, fd.fileno())
                         for path, fd in ((lock, global_guard), (ledger, batch), (marker, owner)))
                     and not status.study._stopped() and status._pointer() == pointer
                     and status._read(pointer) == key and marker.read_bytes() == pointer.name.encode("ascii")
                     and RETIRED.resolve() == RETIRED and RETIRED.is_dir())
        with (RETIRED / key).open("xb") as out:
            out.write(encode(dict(decision=action, at=now, evidence=evidence)))
            out.flush()
            os.fsync(out.fileno())
        return evidence
