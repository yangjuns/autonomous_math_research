"""Plan-pinned request limits, recovery decisions and private ledger views."""

from dataclasses import replace

from . import model_calls, research_agents
from .providers import integer, parse
from .store import digest, encode

ROLES = ("director", "propose", "repair", "challenge", "review")


def policy(agents, reader, role_tokens, retries):
    integer(retries, 0, 2)
    if role_tokens is None:
        role_tokens = {}
    if not isinstance(role_tokens, dict) or set(role_tokens) - set(ROLES):
        raise ValueError("expected a mapping of research roles to token limits")
    schedules = {}
    reservations = {}
    for role in ROLES:
        provider = reader if role == "review" else agents
        initial = integer(role_tokens.get(role, provider.max_tokens), 1, 1_000_000)
        tiers = [initial, initial * 2] if retries else [initial]
        # Revalidate each request. Billable output can include hidden reasoning.
        reservations[role] = [replace(provider, max_tokens=n).bound for n in tiers]
        schedules[role] = tiers
    return {
        "max_retries": retries,
        "retry_on": "settled length only",
        "tokens": schedules,
        "reservations_nusd": reservations,
    }


def preview(s, key, manifest):
    """Mutable root balances stay outside the approval digest."""
    prefix = manifest["prefix"]
    first = (
        s.read(prefix[-1])["next"]
        if prefix
        else ("propose" if manifest["brief"] else "director")
    )
    limit = manifest["recovery"]["reservations_nusd"][first][0]
    view = model_calls.headroom(s, limit, key, manifest["cap_nusd"])
    view["first_role"] = first
    view["partial_budget_warning"] = (
        manifest["worst_case_nusd"]
        > min(view["available_nusd"][name] for name in ("daily", "total", "plan"))
        or manifest["largest_reservation_nusd"] > view["available_nusd"]["per_job"]
        or view["breach"]
    )
    return view


def ledger(s, key):
    rows = s.sql(
        """SELECT a.turn,a.attempt,a.max_tokens,a.failure,a.decision,
                  m.id AS operation,h.tactic AS role,h.parent,m.inputs,
                  m.bound AS reservation_nusd,m.result,m.cost AS cost_nusd,m.breach,
                  r.record
           FROM history h JOIN model_calls m ON m.id=h.attempt
           LEFT JOIN research_attempts a ON a.operation=m.id
           LEFT JOIN research_steps r ON r.operation=m.id
           WHERE h.outcome='started' AND h.direction=? ORDER BY h.seq""",
        ("research " + key,),
    )
    attempts = []
    for row in rows:
        item = dict(row)
        record = item.pop("record")
        if item["turn"] is None:
            # V1 had exactly one operation per turn. Preserve uncertainty about
            # generic failures even if output usage matches the requested cap.
            payload = s.read(item["inputs"])
            item.update(
                turn=len(attempts) + 1,
                attempt=1,
                max_tokens=payload.get(
                    "max_tokens", payload.get("max_completion_tokens")
                ),
                decision="historical",
            )
            if record and s.read(record).get("failed"):
                item.update(failure="legacy_failure", decision="stop")
        if row["result"]:
            result = s.read(row["result"])
            for name in (
                "finish_reason",
                "usage",
                "unverified_tokens",
                "error",
                "http_status",
            ):
                if name in result:
                    item[name] = result[name]
        if not item["decision"]:
            item["decision"] = "resume" if row["result"] else "unresolved"
        attempts.append(item)
    return attempts


def failure(result, row):
    if row["breach"]:
        return "provider_breach"
    if result.get("error") in ("expired", "timeout", "interrupted"):
        return result["error"]
    if "http_status" in result:
        return "http_error"
    if row["cost"] is None:
        return "unknown_charge"
    if result.get("finish_reason") == "length":
        return "length"
    if "error" in result:
        return "incomplete" if result.get("finish_reason") else "dispatch_failed"
    try:
        parse(result["text"])
    except (KeyError, TypeError, ValueError, RecursionError):
        return "malformed_json"
    return "schema_violation"


def dispatch(
    s, key, manifest, records, seq, role, provider, prompt, settings, cohort=None
):
    """A retry has its own operation but no additional research step."""
    schedule = manifest["recovery"]
    rows = s.sql(
        "SELECT * FROM research_attempts WHERE plan=? ORDER BY turn,attempt", (key,)
    ).fetchall()
    pending = [r for r in rows if r["turn"] == seq]
    retry = bool(pending and pending[0]["decision"] == "retry")
    number = 2 if retry else 1
    parent = (
        pending[0]["operation"]
        if retry
        else (records[-1]["operation"] if records else None)
    )
    operation = digest(encode(["research-v2", key, seq, number]))
    existing = len(pending) >= number
    if existing and pending[number - 1]["operation"] != operation:
        raise RuntimeError("unexpected research operation")
    provider = replace(provider, max_tokens=schedule["tokens"][role][number - 1])
    payload = provider.request(*prompt)
    if provider.provider == "gemini" and provider.model == "gemini-4-carbon":
        payload["reasoning_effort"] = "low"
    campaign = model_calls.Campaign(
        key,
        manifest["cap_nusd"],
        role,
        parent,
        seq,
        number,
        manifest["max_calls"],
        schedule["max_retries"],
        cohort,
    )
    result = model_calls.call(
        s,
        operation,
        provider,
        payload,
        None if existing else provider.credential(settings),
        campaign=campaign,
    )
    row = s.sql(
        "SELECT cost,breach FROM model_calls WHERE id=?", (operation,)
    ).fetchone()
    count = len(rows) + int(not existing)
    record = {
        "plan": key,
        "role": role,
        "operation": operation,
        "usage": result.get("usage"),
        "attempt": number,
        "calls": count,
    }
    try:
        record["answer"] = research_agents.validate(
            result, role, manifest["objective"], not records, records
        )
    except (ValueError, TypeError, RecursionError):
        code = failure(result, row)
        if (
            code == "length"
            and number == 1
            and count < manifest["max_calls"]
            and sum(r["attempt"] > 1 for r in rows) < schedule["max_retries"]
        ):
            with s.transaction():
                decide(s, operation, "retry", code)
                s.event(operation, "research retry eligible")
            return None
        record.update(
            failed=True, failure=code, next=None, stop="invalid response: " + code
        )
    return record


def decide(s, operation, decision, code=None):
    changed = s.sql(
        """UPDATE research_attempts SET decision=?,failure=?
           WHERE operation=? AND decision IS NULL""",
        (decision, code, operation),
    )
    if changed.rowcount != 1:
        raise RuntimeError("research attempt already finalized")
