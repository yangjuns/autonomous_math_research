"""Project the formal and continuous analysis ledgers without issuing work."""
from copy import deepcopy
from dataclasses import asdict
from importlib import import_module
import math

import budget_policy
import funding
from lab import shift
from lab.providers import integer
from lab.store import digest, encode
from tools import analysis_calls, analysis_lean_daemon, analysis_status as status


FORMAL = ("formalize", "repair")
STREAM_POINTER = "analysis-continuous.json"


def _check(condition):
    if not condition:
        raise ValueError("unverified analysis ledger")


def _batch(grant, now, stream):
    pointer = shift.LAB / grant.POINTER
    _check(not pointer.is_symlink() and math.isfinite(now))
    key = funding.read(pointer)
    folder, plan = funding.load(shift.LAB / "funding", key)
    root = folder / "trial"
    _check(root.resolve() == root)
    receipt = funding.read(folder / "decision.json")
    rate = grant.RATE
    _check(receipt["key"] == key and receipt["state"] == "approved"
           and receipt["automatic"] is True and receipt["auto_start"] is True
           and receipt["cap"] == plan["cap"] == grant.CAP
           and receipt["authorized_usd"] == grant.CAP / 1e9
           and receipt["exclusive_limit_usd"] == budget_policy.LIMIT_USD
           and plan["start"] <= receipt["time"] <= now and receipt["time"] < plan["expires"]
           and receipt["expires"] == plan["expires"] and plan["provider"] == asdict(rate)
           and plan["bound"] == rate.bound and plan["reasoning_effort"] == "max"
           and plan["workers"] == grant.WORKERS <= 120 and plan["max_calls"] == grant.MAX_CALLS
           and plan["stages"] == list(grant.STAGES) and plan["questions"] == grant.protocol.plan()
           and plan["source"] == grant.protocol.source() and funding.read(root / "budget.json") == grant._caps())
    if stream:
        _check((plan["first_new_id"], plan["end_id"], plan["proposers"]) == (240, 420, 30))
    else:
        _check(plan["candidates"] == 240)
    rows, cohort, slots = status._rows(root, grant, receipt)
    _check(len(rows) <= grant.MAX_CALLS)
    known = {grant.operation(i, stage): (i, stage) for stage in grant.STAGES
             for i in range(240 if stage == "propose" else 0, 420 if stream else 240)}
    seen, events, validated = set(), [], []
    exposure = 0
    for row in rows:
        i, stage = known.pop(row["id"])
        start, settled = row["start"], row["settled"]
        _check(row["actor"] == rate.model and row["direction"] in slots
               and row["bound"] == rate.bound and row["booked"] == row["inputs"]
               and receipt["time"] <= start <= now and start < plan["expires"]
               and (settled is None or start <= settled <= now))
        body = grant.protocol.body(i, stage, folder)
        proof = dict(request_sha256=digest(body), grant=key)
        _check(row["inputs"] not in seen and row["inputs"] == digest(encode(proof)))
        seen.add(row["inputs"])
        deadline = min(plan["expires"], start + rate.timeout)
        answer = None
        if row["cost"] is None:
            exposure += rate.bound
            live = (not row["result"] and not row["breach"] and settled is None
                    and row["outcome"] is None and row["cohort"] == cohort
                    and row["direction"] == "research " + row["plan"]
                    and now < min(deadline, row["expiry"]))
            state = "active" if live else "held"
        else:
            exposure += integer(row["cost"], 0, rate.bound)
            answer = status._answer(root, row)
            state = "done" if answer else "failed"
        if state == "active" or settled is not None and row["evidence"] == row["result"]:
            end = min(deadline, row["expiry"] if settled is None else settled)
            if start < end:
                events.extend(((start, 1, stage), (end, -1, stage)))
        validated.append((i, stage, row, state, answer))
    _check(exposure <= grant.CAP)
    busy = peak = upstream = producers = 0
    for _, delta, stage in sorted(events):
        busy += delta
        upstream += delta * (stage in status.STAGES)
        producers += delta * (stage == "propose")
        _check(busy <= grant.WORKERS and producers <= 30)
        peak = max(peak, upstream)
    validated.sort(key=lambda job: (grant.STAGES.index(job[1]), job[2]["start"]))
    return folder, receipt, validated, peak


def _compiler(grant, folder, i, stage, answer, settled, now):
    """A model response alone cannot establish either a compiler failure or a pass."""
    try:
        src = grant.protocol.answer(folder, i, stage)
        _check(src == answer["proof"])
        key = digest(src.encode())
        path = folder / "compile" / key
        _check(path.resolve() == path)
        raw = funding.read(path)
        receipt = grant.protocol.compiler_receipt(folder, src)
        _check(raw["grant"] == folder.name and settled <= raw["at"] <= now
               and raw["receipt"] == receipt and analysis_lean_daemon.valid(receipt, key))
        return raw["at"], receipt
    except status.ERRORS:
        return None


def _seat(slots, call, questions):
    seat, stage, state = call["seat"], call["stage"], call["state"]
    current = slots.get(seat)
    if stage == "propose":
        if not current or call["start"] >= current["start"]:
            slots[seat] = dict(number=seat, round=call["round"], state=state,
                               start=call["start"], end=call["end"], shard="补派",
                               topic=questions[seat-1], downstream={
                                   k: dict(active=0, done=0, failed=0, held=0) for k in ("derive","verify")})
    elif current and current["round"] == call["round"]:
        current["downstream"][stage][state] += 1


def _queue(parent, grant, folder, rows, expires, now):
    """Subtract inherited dispatches once. Never assign old work to a new proposer."""
    queue = parent.get("queue")
    if queue is None:
        return
    path = folder / "stream-state.json"
    _check(not path.is_symlink())
    state = (funding.read(path) if path.exists()
             else dict(key=folder.name, stop=False, denied=[]))
    _check(state["key"] == folder.name and type(state["stop"]) is bool
           and type(state["denied"]) is list)
    denied = set(state["denied"])
    issued = {s: {i for i, stage, *_ in rows if stage == s} for s in status.STAGES}
    done = {s: {i for i, stage, _, state, _ in rows if stage == s and state == "done"}
            for s in status.STAGES}
    pending = set()
    for i in done["propose"] - issued["derive"]:
        if grant.operation(i, "derive") in denied:
            continue
        try:
            # A proposer can abstain. Require the protocol's actual admission checks.
            grant.protocol.body(i, "derive", folder)
        except status.ERRORS:
            continue
        pending.add(i)
    inherited = {i for i in issued["derive"] if i < 240}
    resumed = issued["verify"] - issued["derive"]
    to_review = {i for i in done["derive"] - issued["verify"] if grant.operation(i, "verify") not in denied}
    queue["derive_waiting"] = max(0, queue["derive_waiting"] - len(inherited)) + len(pending)
    queue["verify_waiting"] = max(0, queue["verify_waiting"] - len(resumed)) + len(to_review)
    queue["ready"] += len(issued["derive"] - inherited) + len(pending)
    queue["done"] += len(done["derive"])
    queue["reviewable"] += len(to_review) + len(issued["verify"] & done["derive"])
    queue["reviewed"] += len(done["verify"])
    queue["stop"] = queue["stop"] and (state["stop"] or now >= expires)


def _merge(parent, now, batches):
    formal = dict(started=0, active=0, returned=0, failed=0, held=0, compiled=0,
                  compile_failed=0, rebuilt=0, waiting=0, checked=0, papers=0, at=0, spent=0, reserved=0)
    slots = {s["number"]: s for s in parent["proposers"]}
    limits = parent.get("limits") or {}
    tags = {call["id"] for call in parent["calls"]}
    issued, compiled, failed = set(), set(), set()
    for grant, stream in batches:
        folder, receipt, rows, peak = _batch(grant, now, stream)
        formal["at"] = max(formal["at"], receipt["time"])
        questions = grant.protocol.plan()
        for i, stage, row, state, answer in rows:
            analysis_calls.add(parent["calls"], limits, folder, row, stage,
                               i-120 if i >= 120 else i, i >= 120, state, now)
            call = parent["calls"][-1]
            _check(call["id"] not in tags)
            tags.add(call["id"])
            totals = formal if stage in FORMAL else parent
            totals["at"] = max(totals["at"], row["settled"] or row["start"])
            cost = row["cost"]
            field = "reserved" if cost is None else "spent"
            totals[field] = round(totals[field] + (row["bound"] if cost is None else cost) / 1e9, 9)
            if stage in FORMAL:
                formal["started"] += 1
                formal["returned" if state == "done" else state] += 1
                if stage == "formalize":
                    issued.add(i)
                if answer:
                    checked = _compiler(grant, folder, i, stage, answer, row["settled"], now)
                    if checked:
                        when, result = checked
                        formal["at"] = max(formal["at"], when)
                        if result["ok"]:
                            compiled.add(i)
                        elif result["reason"] in ("compile_error", "axioms", "inconsistent"):
                            failed.add(i)
                continue
            parent[state] += 1
            parent[stage][state] += 1
            if stage == "verify" and answer:
                parent["verdicts"][status.verdict(answer)] += 1
            _seat(slots, call, questions)
        if stream:
            parent["peak"] = max(parent["peak"], peak, parent["active"])
            _queue(parent, grant, folder, rows, receipt["expires"], now)
    parent["limits"] = limits or None
    parent["proposers"] = [slots[i] for i in sorted(slots)]
    formal["waiting"] = max(0, parent["verdicts"]["pass_count"] - len(issued))
    formal["compiled"] = formal["rebuilt"] = len(compiled)  # daemon.valid enforces two clean builds
    formal["compile_failed"] = len(failed - compiled)
    parent["formal"] = formal


def add(parent, now):
    """Merge only complete validated snapshots. A corrupt later ledger invalidates the view."""
    if not parent:
        return parent
    try:
        from tools import analysis_formal_grant as grant
        batches = []
        pointer = shift.LAB / grant.POINTER
        if pointer.exists() or pointer.is_symlink():
            batches.append((grant, False))
        pointer = shift.LAB / STREAM_POINTER
        if pointer.exists() or pointer.is_symlink():
            batches.append((import_module("tools.analysis_stream_grant"), True))
        if batches:
            merged = deepcopy(parent)
            _merge(merged, now, batches)
            parent.update(merged)
        return parent
    except status.ERRORS:
        return None
