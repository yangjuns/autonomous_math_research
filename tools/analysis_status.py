"""Read-only aggregate of approved analysis API operations. Never return request or response text."""
from dataclasses import asdict
import math
import re
import sqlite3

import budget_policy
import funding
from lab import model_calls, shift
from lab.providers import integer, parse
from lab.store import digest, encode
from tools import analysis_calls, astra_budget, growth_study as study, review_integrity

STAGES = ("propose", "derive", "verify")
ERRORS = review_integrity.ERRORS + (ImportError,)


def _object(root, key):
    if not astra_budget.ID.fullmatch(key):
        raise ValueError("invalid object ID")
    path = root / "objects" / key
    if path.resolve() != path:
        raise ValueError("indirect object")
    raw = path.read_bytes()
    if digest(raw) != key:
        raise ValueError("object digest mismatch")
    return parse(raw)


def _answer(root, row):
    try:
        if (row["breach"] or row["outcome"] != "success" or row["evidence"] != row["result"]
                or not row["settled"] or row["settled"] < row["start"]):
            return None
        result = _object(root, row["result"])
        if ("error" in result or result["model"] != study.RATE.model
                or integer(result["usage"]["cost_nusd"]) != row["cost"]):
            return None
        item = parse(result["text"])
        if (isinstance(item, dict) and set(item) == {"claim", "proof", "limit"}
                and all(isinstance(v, str) and 1 <= len(v.strip()) <= 6000 for v in item.values())):
            return item
    except ERRORS:
        return None


def _queue(folder, dispatched, limit):
    """A proposal index is cumulative. Never count its already issued calls as waiting."""
    try:
        path = folder / "queue-state.json"
        if path.is_symlink():
            return None
        state = funding.read(path)
        if type(state["stop"]) is not bool:
            return None
        indexes = {}
        for name in ("ready", "done", "reviewable", "reviewed"):
            items = state[name]
            if (not isinstance(items, list) or len(items) > limit
                    or any(type(i) is not int or not 0 <= i < limit for i in items)):
                return None
            indexes[name] = set(items)
            if len(indexes[name]) != len(items):
                return None
        if not indexes["reviewed"] <= indexes["reviewable"] <= indexes["done"] <= indexes["ready"]:
            return None
        return dict(**{k: len(v) for k, v in indexes.items()}, stop=state["stop"],
                    derive_waiting=len(indexes["ready"] - indexes["done"] - dispatched["derive"]),
                    verify_waiting=len(indexes["reviewable"] - indexes["reviewed"] - dispatched["verify"]))
    except ERRORS:
        return None


def _rows(root, grant, receipt):
    """Freeze the decision, start events, terminal receipts and outstanding leases at one cut."""
    with review_integrity._ledger(root) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        spec, = db.execute("SELECT spec FROM claims WHERE id=? AND current=1", (grant.GRANT,)).fetchone()
        frozen = _object(root, spec)
        slots = [dict(plan=digest(encode(dict(grant=receipt["key"], slot=i)))) for i in range(grant.WORKERS)]
        if (frozen["decision"] != receipt or _object(root, frozen["cohort"]) != dict(
                workers=grant.WORKERS, plans=slots, purpose=model_calls.INDEPENDENT_BATCH)):
            raise ValueError("unmatched grant")
        rows = db.execute("""
            SELECT m.*, h.at AS start, h.actor, h.inputs AS booked, h.direction,
                   t.outcome, t.evidence, l.expiry, l.cohort, l.plan
            FROM model_calls m
            LEFT JOIN history h ON h.attempt=m.id AND h.outcome='started'
            LEFT JOIN history t ON t.attempt=m.id AND t.outcome!='started'
            LEFT JOIN cohort_leases l ON l.operation=m.id
        """).fetchall()
    return rows, frozen["cohort"], {"research " + s["plan"] for s in slots}


def verdict(answer):
    first = re.match(r"^(通过|退回|未决)(?:[。．.、，,：:！!\s]|$)", answer["claim"].strip())
    return {"通过":"pass_count","退回":"returned","未决":"unresolved"}.get(
        first[1] if first else "", "unclassified")


def summary(now, *, parent_only=False):
    from tools import analysis_grant
    parent = _report(now, analysis_grant)
    if parent_only or not parent:
        return parent
    from tools import analysis_refill_grant as extra
    if (shift.LAB / extra.POINTER).exists():
        current = _report(now, extra, refill=True)
        if not current:
            return None
        parent = merge(parent,current)
    from tools import analysis_later_status
    return analysis_later_status.add(parent,now)


def merge(parent, second):
    for key in STAGES:
        for status, number in second[key].items():
            parent[key][status] += number
    for key in ("active","done","failed","held","spent","reserved"):
        parent[key] = round(parent[key] + second[key], 9)
    parent["calls"].extend(second["calls"])
    parent["limits"] = second["limits"]
    parent["at"] = max(parent["at"], second["at"])
    for name,n in second["verdicts"].items():
        parent["verdicts"][name] += n
    current = {m["number"]:m for m in parent["proposers"]}
    for m in second["proposers"]:
        if m["start"] >= current.get(m["number"],{}).get("start",0):
            current[m["number"]] = m
    parent["proposers"] = [current[i] for i in sorted(current)]
    parent["peak"] = max(parent["peak"],second["peak"],parent["active"])
    parent["refill"] = dict(started=sum(second["propose"].values()),active=second["propose"]["active"])
    if parent.get("queue") and second.get("queue"):
        for k,n in second["queue"].items():
            if k=="stop":
                parent["queue"][k] = parent["queue"][k] and n
            else:
                parent["queue"][k] += n
    return parent


def _report(now, grant, refill=False):
    """Return stage counts, peak request overlap and dollar balances for the single frozen batch."""
    try:
        pointer = shift.LAB / grant.POINTER
        if pointer.is_symlink() or not math.isfinite(now):
            return None
        key = funding.read(pointer)
        folder, plan = funding.load(shift.LAB / "funding", key)
        receipt = funding.read(folder / "decision.json")
        root = folder / "trial"
        if not (receipt["key"] == key and receipt["state"] == "approved"
                and receipt["automatic"] is True and receipt["auto_start"] is True
                and receipt["cap"] == plan["cap"] == grant.CAP
                and receipt["authorized_usd"] == grant.CAP / 1e9
                and receipt["exclusive_limit_usd"] == budget_policy.LIMIT_USD
                and plan["start"] <= receipt["time"] <= now and receipt["time"] < plan["expires"]
                and receipt["expires"] == plan["expires"] and plan["provider"] == asdict(study.RATE)
                and plan["bound"] == study.RATE.bound and plan["reasoning_effort"] == "max"
                and plan["workers"] == grant.WORKERS and plan["max_calls"] == grant.MAX_CALLS
                and plan["questions"] == grant.protocol.plan()
                and funding.read(root / "budget.json") == grant._caps()):
            return None
        rows, cohort, slots = _rows(root, grant, receipt)
        known = {grant.operation(i, stage): (i, stage) for stage in STAGES
                 for i in range(30 if not refill and stage == "propose" else grant.WORKERS)}
        totals = {stage: dict(active=0, done=0, failed=0, held=0) for stage in STAGES}
        spent = reserved = 0
        at = receipt["time"]
        events, seen, answers = [], set(), {}
        dispatched = {stage: set() for stage in STAGES}
        slots_view = []
        calls, limits = [], {}
        descendants = {}
        verdicts = dict(pass_count=0,returned=0,unresolved=0,unclassified=0)

        # Reconstruct descendant requests only from validated results in this read transaction.
        def lookup(_, index, predecessor):
            answer, when = answers[index, predecessor]
            if when > start:
                raise ValueError("request preceded its source")
            return answer

        for row in sorted(rows, key=lambda x: STAGES.index(known[x["id"]][1])):
            i, stage = known.pop(row["id"])
            dispatched[stage].add(i)
            start, settled = row["start"], row["settled"]
            if (row["actor"] != study.RATE.model or row["direction"] not in slots
                    or row["bound"] != study.RATE.bound or row["booked"] != row["inputs"]
                    or not receipt["time"] <= start <= now or start >= plan["expires"]
                    or settled is not None and not start <= settled <= now):
                return None
            body = grant.protocol.body(i, stage, folder, lookup=lookup)
            proof = dict(request_sha256=digest(body), grant=key)
            if row["inputs"] in seen or row["inputs"] != digest(encode(proof)):
                return None
            seen.add(row["inputs"])
            at = max(at, settled or start)
            deadline = min(plan["expires"], start + study.RATE.timeout)
            if row["cost"] is None:
                reserved += row["bound"]
                active = (not row["result"] and not row["breach"] and settled is None
                          and row["outcome"] is None and row["cohort"] == cohort
                          and row["direction"] == "research " + row["plan"]
                          and now < min(deadline, row["expiry"]))
                state = "active" if active else "held"
            else:
                spent += integer(row["cost"], 0, row["bound"])
                answer = _answer(root, row)
                state = "done" if answer else "failed"
                if answer:
                    answers[i, stage] = answer, settled
                    if stage=="verify":
                        verdicts[verdict(answer)] += 1
            analysis_calls.add(calls,limits,folder,row,stage,i,refill,state,now)
            totals[stage][state] += 1
            if stage == "propose":
                descendants[i] = {s: dict(active=0, done=0, failed=0, held=0)
                                  for s in ("derive", "verify")}
                slots_view.append(dict(number=i%30+1, round=i//30+2 if refill else 1, state=state, start=start, end=settled,
                                       shard=i%2+1 if not refill else "补派", topic=grant.protocol.plan()[i%30],
                                       downstream=descendants[i]))
            else:
                # Four child IDs are assigned to each proposer. Show only
                # validated stage counts, never the text of a private draft.
                descendants[i if refill else i // 4][stage][state] += 1
            # Half-open intervals exclude handoffs. An unclosed, expired reservation
            # does not establish that a request remained in flight until its timeout.
            if state == "active" or settled is not None and row["evidence"] == row["result"]:
                end = min(settled, deadline) if settled is not None else min(row["expiry"], deadline)
                if start < end:
                    events.extend(((start, 1), (end, -1)))
        peak = running = 0
        for _, change in sorted(events):
            running += change
            peak = max(peak, running)
        if peak > grant.WORKERS or spent + reserved > grant.CAP:
            return None
        counts = {name: sum(totals[s][name] for s in STAGES) for name in totals["propose"]}
        result = dict(**totals, **counts, spent=spent / 1e9, reserved=reserved / 1e9, peak=peak, at=at)
        result.update(calls=calls, limits=limits or None)
        result["verdicts"] = verdicts
        result["proposers"] = sorted(slots_view, key=lambda r: r["number"])
        queue = _queue(folder, dispatched, grant.WORKERS)
        if refill:
            if plan["source"] != grant.protocol.source():
                return None
            state = folder/"refill-state.json"
            stopped = now >= plan["expires"] or (state.is_file() and funding.read(state)["stop"])
            denials = set(funding.read(state)["denied"]) if state.is_file() else set()
            def pending(before, after):
                return sum(s==before and i not in dispatched[after] and grant.operation(i, after) not in denials
                           for i,s in answers)
            d, v = pending("propose","derive"), pending("derive","verify")
            queue = dict(ready=len(dispatched["derive"])+d, done=totals["derive"]["done"],
                         reviewable=len(dispatched["verify"])+v, reviewed=totals["verify"]["done"],
                         derive_waiting=d, verify_waiting=v, stop=stopped)
        if queue is not None:
            result["queue"] = queue
        return result
    except ERRORS:
        return None
