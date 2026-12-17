"""Read-only traffic and billing for the current P vs NP draft and audit grant."""
from dataclasses import asdict
import math
import sqlite3
from statistics import median

import budget_policy
import funding
from lab import mission, shift
from lab.providers import integer, parse
from lab.store import digest, encode
from tools import pursuit, analysis_status, astra_budget, growth_study as study, review_integrity, separation as grant


# A pointer cannot make a previous plan current by naming its content digest.
INDEPENDENT_POINTERS = {
    **{item.pointer: (item.questions, item.cap) for item in reversed(grant.agenda.STUDIES)},
    "separation-certificates.json": (grant.protocol.CERTIFICATES, 15_000_000_000),
    "separation-independent.json": (grant.protocol.INDEPENDENT, 15_000_000_000),
}
BATCHES = {
    **INDEPENDENT_POINTERS,
    "separation-next.json": (grant.protocol.TOPICS[1:], 17_000_000_000),
    "separation.json": (grant.protocol.TOPICS, 18_000_000_000),
}
RATE = study.RATE
STAGES = {"draft": "分离初稿", "audit": "分离复审"}


def _require(ok):
    if not ok:
        raise ValueError("unverified separation ledger")


def _read(path):
    _require(path.resolve() == path and path.is_file())
    return funding.read(path)


def _approval(pointer, key, now):
    _require(astra_budget.ID.fullmatch(key))
    folder = shift.LAB / "funding" / key
    plan = _read(folder / "plan.json")
    _require(digest(encode(plan)) == key)
    scope = plan["proof_scope"]
    # Preserve historical receipts when the next proof review replaces the live one.
    fields = ("plan", "step") if "plan" in scope or "step" in scope else ("reviewed_at",)
    questions, cap = BATCHES[pointer.name]
    item = next((entry for entry in grant.agenda.STUDIES if entry.pointer == pointer.name), None)
    _require(all(scope[k] == v for k, v in grant.protocol.scope_for(item).items())
             and all(isinstance(scope[k], str) and scope[k].strip() for k in fields))
    if item and item.lanes:
        _require(plan["manifest"] == item.manifest and plan["lanes"] == list(item.lanes))
    if window := pursuit.config(item):
        _require((plan["parallel"],plan["depth"]) == window)
    final = pursuit.final_review(item)
    _require((plan.get("review_mode") == "final") == final)
    # The original sequential pilots had 12 and 11 questions but only ten seats.
    workers = (grant.protocol.WORKERS if pointer.name in ("separation.json", "separation-next.json")
               else grant.protocol.workers_for(questions))
    _require(plan["questions"] == list(questions) and integer(plan["workers"]) == workers
             and integer(plan["max_calls"]) == len(questions) + (len(set(item.lanes)) if final else len(questions))
             and integer(plan["cap"]) == cap < budget_policy.LIMIT_USD * 10**9)
    _require(plan["provider"] == asdict(RATE) and plan["bound"] == RATE.bound
             and plan["reasoning_effort"] == "max" and plan["store"] is False
             and plan["service_tier"] == "default" and plan["tools"] == []
             and plan["destination"] == "https://" + astra_budget.HOST + astra_budget.PATH)
    receipt = _read(folder / "decision.json")
    _require(receipt["key"] == key and receipt["state"] == "approved"
             and receipt["automatic"] is True and receipt["auto_start"] is True
             and isinstance(receipt["approved_by"], str) and receipt["approved_by"].strip()
             and receipt["cap"] == cap and receipt["authorized_usd"] == cap / 1e9
             and receipt["exclusive_limit_usd"] == budget_policy.LIMIT_USD
             and integer(plan["start"]) <= receipt["time"] <= now
             and receipt["time"] < receipt["expires"] == integer(plan["expires"]))
    root = folder / "trial"
    _require(_read(root / "budget.json") == dict(
        total_nusd=cap, daily_nusd=cap, per_job_nusd=RATE.bound))
    return root, plan, receipt


def _funded(key, plan):
    """A withdrawn allowance stops dispatch without erasing the frozen trial's receipts."""
    try:
        book = _read(shift.LAB / "shift-budget.json")
        return (book["start"] <= plan["start"] < plan["expires"] <= book["end"]
                and plan["shift"] == {k: book[k] for k in ("start", "end", "cap_nusd")}
                and book["claims"].get("funding/" + key) == plan["cap"]
                and not shift._over_limit(book))
    except analysis_status.ERRORS:
        return False


def _ledger(root, receipt):
    """Read the frozen grant, pause flag, starts, terminal events and leases at one cut."""
    # Read the plan by its signed digest. Current controller capacity does not
    # determine which seats belonged to a prior grant.
    plan = _read(root.parent / "plan.json")
    _require(digest(encode(plan)) == receipt["key"])
    with review_integrity._ledger(root) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        spec, = db.execute("SELECT spec FROM claims WHERE id=? AND current=1", (grant.GRANT,)).fetchone()
        frozen = analysis_status._object(root, spec)
        expected = grant.cohort(receipt["key"], lambda obj: digest(encode(obj)), plan["workers"])
        cohort = frozen["cohort"]
        _require(encode(frozen) == encode(dict(decision=receipt, cohort=cohort))
                 and encode(analysis_status._object(root, cohort)) == encode(expected))
        paused, = db.execute("SELECT paused FROM control WHERE id=1").fetchone()
        rows = db.execute("""
            SELECT m.*, h.at AS start, h.actor, h.inputs AS booked, h.direction, h.job, h.tactic,
                   h.direction='research '||a.plan AND h.tactic=a.role AND a.attempt=1
                     AND a.parent IS NULL AND a.max_tokens=? AS assigned,
                   t.actor=h.actor AND t.job=h.job AND t.inputs=h.inputs AND t.direction=h.direction AS matched,
                   t.seq AS terminal, t.at AS finished, t.outcome, t.evidence, l.expiry, l.cohort, l.plan
            FROM model_calls m
            LEFT JOIN research_attempts a ON a.operation=m.id
            LEFT JOIN history h ON h.attempt=m.id AND h.outcome='started'
            LEFT JOIN history t ON t.attempt=m.id AND t.outcome IS NOT 'started'
            LEFT JOIN cohort_leases l ON l.operation=m.id
        """, (RATE.max_tokens,)).fetchall()
    calls = {r["id"]: r for r in rows}
    _require(len(calls) == len(rows) and paused in (0, 1))
    return calls, paused, cohort, {"research " + s["plan"] for s in expected["plans"]}


def _priced(result, row):
    usage = result["usage"]
    inp = integer(usage["input_tokens"], 1, RATE.input_limit)
    out = integer(usage["output_tokens"], 0, RATE.max_tokens)
    read = integer(usage["cached_tokens"], 0, inp)
    write = integer(usage["cache_write_tokens"], 0, inp - read)
    cost = ((inp - read - write) * RATE.input_nusd + read * RATE.cached_nusd
            + write * RATE.cache_write_nusd + out * RATE.output_nusd)
    _require(cost == integer(usage["cost_nusd"]) == row["cost"])


def _invalid_answer(root, row):
    _require(not row["breach"] and row["matched"] and row["outcome"] == "invalid answer"
             and row["result"] and row["evidence"] == row["result"] and row["terminal"]
             and row["finished"] is not None and row["settled"] is not None)
    result = analysis_status._object(root, row["result"])
    _require(result["error"] == "invalid answer" and result["model"] == RATE.model)
    _priced(result, row)


def _answer(root, row):
    """A paid invalid answer is still a charge, never an input for the next stage."""
    try:
        _require(row["breach"] == 0 and row["outcome"] == "success" and row["matched"]
                 and row["evidence"] == row["result"] and row["settled"] is not None
                 and row["finished"] is not None)
        result = analysis_status._object(root, row["result"])
        _require("error" not in result and result["model"] == RATE.model)
        _priced(result, row)
        answer = parse(result["text"])
        _require(isinstance(answer, dict) and set(answer) == {"claim", "proof", "limit"}
                 and all(isinstance(v, str) and 1 <= len(v.strip()) <= 6000 for v in answer.values())
                 and not astra_budget.PRIVATE.search(encode(answer).decode()))
        return answer
    except analysis_status.ERRORS:
        return None


def _timing(folder, op, start, cutoff):
    """Require an observed send. A reservation or an open connection alone is insufficient."""
    try:
        path = folder / "timing" / op
        _require(path.resolve() == path and path.stat().st_size <= 2048)
        trace = _read(path)
        at = trace["at"]
        ms = integer(trace["ms"])
        sent_ms = integer(trace["sent_ms"], 0, ms)
        sent, last = at + sent_ms / 1000, at + ms / 1000
        _require(type(at) in (int, float) and start <= at <= sent <= last and sent <= cutoff)
        event = trace["state"]
        if last > cutoff:
            # The transport may replace its file while a patrol reads other
            # ledgers. Use only a recorded transition at or before this cut.
            transitions = trace.get("trace")
            _require(isinstance(transitions, list) and 0 < len(transitions) <= 12)
            previous, observed = -1, None
            for step, label in transitions:
                step = integer(step, 0, ms)
                _require(step >= previous and isinstance(label, str))
                previous = step
                if sent_ms <= step and at + step / 1000 <= cutoff:
                    observed = step, label
            _require(observed is not None)
            ms, event = observed
            last = at + ms / 1000
            if event == "sent" and ms == sent_ms:
                return sent, last, "sent"
        if event in ("response.completed", "response.incomplete", "response.failed", "error",
                     "json", "connection_or_protocol_error", "timeout"):
            return sent, last, None
        _require("terminal" not in trace and "reason" not in trace and "error_code" not in trace)
        if event == "sent" and "status" not in trace:
            return sent, last, "sent"
        if event in ("headers", "response.created", "response.in_progress", "data"):
            _require(integer(trace["status"]) == 200)
            integer(trace["headers_ms"], sent_ms, ms)
            return sent, last, "headers" if event == "headers" else "streaming"
    except analysis_status.ERRORS:
        pass
    return None, None, None


def _refusal_digest(folder, op):
    """Narrow terminal evidence. An HTTP failure or a broken stream never qualifies."""
    _require(astra_budget.ID.fullmatch(op))
    path = folder / "timing" / op
    _require(path.resolve() == path and path.stat().st_size <= 2048)
    t = _read(path)
    _require(t["status"] == 200 and t["reason"] == "provider"
             and t["state"] == t["terminal"] == "error"
             and t["error_code"] == "invalid_prompt" and t.get("prompt_refusal") == 1
             and "incomplete_reason" not in t and "param" not in t
             and 0 <= integer(t["sent_ms"]) <= integer(t["headers_ms"]) <= integer(t["ms"])
             and t["trace"][-1] == [t["ms"], "error"])
    return digest(encode(t))


def _rejected(root, op, row):
    """Only new signed plans can finish one lane with a retained reservation."""
    if (row["cost"] is not None or row["breach"] or not row["result"]
            or row["outcome"] != "unverified response"):
        return False
    plan = _read(root.parent / "plan.json")
    if plan.get("rejection_policy") != grant.ISOLATION:
        return False
    _require(digest(encode(plan)) == root.parent.name and "parallel" in plan
             and row["id"] == row["job"] == op and row["assigned"] and row["matched"]
             and row["bound"] == plan["bound"] == RATE.bound and row["terminal"]
             and row["inputs"] == row["booked"] and row["result"] == row["evidence"]
             and row["expiry"] is None and row["plan"] is None and row["cohort"] is None
             and row["start"] <= row["settled"] <= row["finished"])
    sent, last, transport = _timing(root.parent, op, row["start"], row["settled"])
    _require(sent is not None and sent <= last <= row["settled"] and transport is None)
    receipt = analysis_status._object(root, row["result"])
    _require(receipt == dict(error="unverified response", error_code="invalid_prompt",
                             refusal_trace=_refusal_digest(root.parent, op)))
    return True


def _peak(events):
    busy = set()
    peak = 0
    # A slot may change owners at the same timestamp. Ends must be applied first.
    for _, delta, slot in sorted(events):
        if delta < 0:
            busy.remove(slot)
        else:
            _require(slot not in busy)
            busy.add(slot)
            peak = max(peak, len(busy))
    return peak


def _report(pointer, key, now, *, cadence=False):
    root, plan, receipt = _approval(pointer, key, now)
    rows, paused, cohort, slots = _ledger(root, receipt)
    _require(len(rows) <= plan["max_calls"])
    stopped = paused or study._stopped() or now + RATE.timeout >= plan["expires"] or not _funded(key, plan)
    at = receipt["time"]
    source = str(root.relative_to(shift.LAB))
    drafts = reviews = spent = reserved = held = failed = inadmissible = 0
    stages = dict(draft=0, audit=0)
    calls, events, seen = [], [], set()
    independent = pointer.name in INDEPENDENT_POINTERS
    if independent:
        try:
            stopped |= not mission.related(plan, _read(mission.PROOF))
        except analysis_status.ERRORS:
            stopped = True
    first_sent = last_receipt = oldest_inflight = None
    durations = {"draft": [], "handoff": [], "audit": [], "pair": []}
    released = receipt["time"] if independent else None
    chain = "parallel" in plan
    final = plan.get("review_mode") == "final"
    # Only new signed final-review plans may curtail a series of paid bad drafts.
    # Historical orders used all remaining steps even when no draft was usable.
    failure_limit = plan.get("draft_failure_limit")
    if "draft_failure_limit" in plan:
        _require(final and chain and type(failure_limit) is int and failure_limit == 2)
    failures = {}
    last_index = {lane: i for i, lane in enumerate(plan["lanes"])} if final else {}
    closed = set()
    intermediate, concluded, cut_short, no_audit = [], [], [], []
    predecessors = {}
    isolated = set()
    skipped = []
    for index, question in enumerate(plan["questions"]):
        lane = plan["lanes"][index] if chain else None
        if lane in isolated or lane in closed:
            # No call is consumed here. A later dispatch on this lane leaves
            # an unmatched ledger row and invalidates the whole report.
            skipped.append(index + 1)
            continue
        previous, boundary = predecessors.get(lane, (None, receipt["time"]))
        parent_pair = completed = None
        draft = None
        draft_sent = draft_end = None
        earliest = receipt["time"] if index == 0 else released
        if chain:
            earliest = boundary
        early = final and index < last_index[lane]
        for stage, title in STAGES.items():
            if stage == "audit" and early and not pursuit.decisive(draft):
                intermediate.append(index + 1)
                parent_pair = pursuit.carry(draft)
                completed = earliest
                break
            op = digest(encode([grant.GRANT, question, stage]))
            row = rows.pop(op, None)
            if row is None:
                if independent and stage == "audit" and draft is not None:
                    # A valid receipt need not fit the separate review envelope.
                    try:
                        grant.protocol.body(question, draft)
                    except ValueError:
                        inadmissible += 1
                        no_audit.append(index + 1)
                        if early:
                            closed.add(lane)
                            cut_short.append(index + 1)
                        completed = earliest
                break
            start, settled, end = row["start"], row["settled"], row["finished"]
            _require(earliest is not None and earliest <= start <= now and start < plan["expires"]
                     and (settled is None or start <= settled <= now)
                     and (end is None or start <= end <= now)
                     and row["job"] == op and row["actor"] == RATE.model and row["direction"] in slots
                     and row["tactic"] == "independent" and row["assigned"]
                     and row["bound"] == RATE.bound and row["breach"] in (0, 1))
            proof = dict(request_sha256=digest(grant.protocol.body(question, draft, previous=previous)), grant=key)
            _require(row["inputs"] == row["booked"] == digest(encode(proof))
                     and row["inputs"] not in seen and analysis_status._object(root, row["inputs"]) == proof)
            seen.add(row["inputs"])
            sent, last, transport = _timing(root.parent, op, start, end or now)
            if sent is not None and (first_sent is None or sent < first_sent):
                first_sent = sent
            if stage == "audit" and sent is not None and draft_end is not None:
                durations["handoff"].append(sent - draft_end)
            at = max(at, start, end or start, settled or start, last or start)
            deadline = min(plan["expires"], start + RATE.timeout)
            answer = None
            if row["cost"] is None:
                reserved += row["bound"]
                leased = (not row["breach"] and row["result"] is None and settled is None
                          and row["terminal"] is None and row["cohort"] == cohort
                          and start + RATE.timeout < plan["expires"]
                          and row["direction"] == "research " + row["plan"]
                          and math.isfinite(row["expiry"]) and now < min(deadline, row["expiry"]))
                state = "inflight" if leased and transport else "held"
                if chain and _rejected(root, op, row):
                    state = "rejected"
                    isolated.add(lane)
                elif state == "inflight":
                    deadline = min(deadline, row["expiry"])
                    stages[stage] += 1
                    if oldest_inflight is None or sent < oldest_inflight:
                        oldest_inflight = sent
                else:
                    held += 1
                    stopped |= not leased
            else:
                spent += integer(row["cost"], 0, row["bound"])
                answer = _answer(root, row)
                if answer and sent is not None:
                    if last_receipt is None or end > last_receipt:
                        last_receipt = end
                    durations[stage].append(end - sent)
                    if stage == "audit" and draft_sent is not None:
                        durations["pair"].append(end - draft_sent)
                state = "success" if answer else "failed"
                if not answer:
                    if chain:
                        _invalid_answer(root, row)
                    failed += 1
                    stopped |= bool(row["breach"] or (not independent and index == 0 and stage == "draft"))
                elif stage == "draft":
                    drafts += 1
                    draft = answer
                    draft_sent, draft_end = sent, end
                    earliest = max(settled, end)
                    if index == 0 and not independent:
                        released = earliest
                else:
                    reviews += 1
                    if chain:
                        parent_pair = pursuit.context(draft, answer)
                if chain and (stage == "audit" or state == "failed"):
                    completed = max(settled, end)
                if failure_limit and stage == "draft":
                    failures[lane] = failures.get(lane, 0) + 1 if not answer else 0
                    if failures[lane] >= failure_limit:
                        closed.add(lane)
                if early and stage == "audit":
                    closed.add(lane)
                    (concluded if answer else cut_short).append(index + 1)
            call = dict(id=digest(encode([source, op]))[:10], model=RATE.model, stage=title,
                        start=sent if sent is not None else start, end=end, state=state)
            if cadence:
                # The public start can fall back to a reservation. Only a
                # recorded send and a matching terminal receipt bound a span.
                call["confirmed_span"] = bool(sent is not None and end is not None and settled is not None
                                              and row["matched"] and row["result"]
                                              and row["evidence"] == row["result"])
            if state == "inflight":
                call.update(transport=transport, deadline=deadline, last=last)
            calls.append(call)
            # Never infer a historical interval from an abandoned reservation.
            if sent is not None and (state == "inflight" or (
                    end is not None and row["matched"] and row["result"] and row["evidence"] == row["result"])):
                until = deadline if end is None else min(end if transport else last, deadline)
                if sent < until:
                    events.extend(((sent, 1, row["direction"]), (until, -1, row["direction"])))
            if not answer:
                break
        if chain:
            predecessors[lane] = parent_pair, completed
    _require(not rows and spent + reserved <= plan["cap"])
    total, active = len(plan["questions"]), sum(stages.values())
    exhausted = (len(calls) >= plan["max_calls"] or spent + reserved + RATE.bound > plan["cap"]
                 or reviews + len(intermediate) + failed + inadmissible + len(isolated) + len(skipped) == total)
    details = {}
    if final:
        details.update(review_mode="final", intermediate=len(intermediate),
                       intermediate_indices=intermediate, early_finished=len(concluded),
                       concluded_indices=concluded, cut_short=len(cut_short),
                       cut_short_indices=cut_short, inadmissible_indices=no_audit)
    if reviews + len(intermediate) + len(skipped) == total and not isolated:
        state = "done"
    elif stopped or (not active and not held and exhausted):
        state = "stopped"
    else:
        state = "active" if active else "ready"
    latency = {name: dict(n=len(values), median_ms=round(1000 * median(values)))
               for name, values in durations.items() if values}
    return dict(**details, state=state, independent=independent, workers=plan["workers"], total=total,
                drafts=drafts, reviews=reviews, active=active, held=held,
                rejected=len(isolated), skipped=len(skipped), skipped_indices=skipped,
                latency=latency, certificates=independent and pointer.name != "separation-independent.json",
                study=next((s.title for s in grant.agenda.STUDIES if s.pointer == pointer.name), None),
                failed=failed, inadmissible=inadmissible, spent=spent / 1e9, reserved=reserved / 1e9, at=at, peak=_peak(events),
                first_sent=first_sent, last_receipt=last_receipt, oldest_inflight=oldest_inflight,
                stages=stages, calls=sorted(calls, key=lambda c: c["start"]))


def _pointer():
    for name in BATCHES:
        pointer = shift.LAB / name
        try:
            pointer.lstat()
        except FileNotFoundError:
            continue
        return pointer


def summary(now):
    """Never fall back to the previous batch when a newer pointer is invalid."""
    try:
        pointer = _pointer()
        if pointer is None:
            return None
        _require(type(now) in (int, float) and math.isfinite(now))
        key = _read(pointer)
        report = _report(pointer, key, now)
        _require(_pointer() == pointer and _read(pointer) == key)
        return report
    except analysis_status.ERRORS:
        return {"state": "unknown"}
