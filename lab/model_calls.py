"""At most one billable dispatch per operation, including across controller restarts."""

import http.client
import time
from dataclasses import dataclass

from . import history, shift
from .providers import HTTPStatusError, integer, parse

MAX_COHORT_WORKERS = 32
MAX_INDEPENDENT_WORKERS = 120
INDEPENDENT_BATCH = "independent one-turn research v1"


def balance(s):
    day = int(s.clock() // 86400) * 86400
    return dict(
        s.sql(
            """
        SELECT coalesce(sum(cost),0) AS spent_nusd,
               coalesce(sum(cost) FILTER (WHERE settled>=?),0) AS today_nusd,
               coalesce(sum(bound) FILTER (WHERE cost IS NULL),0) AS reserved_nusd
        FROM model_calls""",
            (day,),
        ).fetchone()
    )


def outstanding(s):
    return [
        dict(row)
        for row in s.sql(
            """SELECT id, bound AS reserved_nusd, result FROM model_calls
               WHERE cost IS NULL AND bound > 0"""
        )
    ]


def reconcile(s, operation, amount, receipt):
    """Trusted operator only. Record a confirmed charge without issuing another request."""
    integer(amount)
    if not receipt.strip():
        raise ValueError("billing evidence reference required")
    with s.transaction():
        row = s.sql(
            "SELECT * FROM model_calls WHERE id=? AND cost IS NULL AND bound>0",
            (operation,),
        ).fetchone()
        if not row:
            raise ValueError("no outstanding reservation")
        cfg = history.config(s)
        if (cfg["lease"] == operation and cfg["expiry"] > s.clock()) or any(
            row["operation"] == operation for row in history.active_cohort(s, s.clock())
        ):
            raise RuntimeError("call still in progress")
        result = row["result"]
        if not result:
            result = s.put({"error": "interrupted"})
            history.outcome(s, operation, "interrupted", result)
        s.sql(
            """UPDATE model_calls SET cost=?,settled=?,result=?,breach=breach OR ?
               WHERE id=?""",
            (amount, s.clock(), result, amount > row["bound"], operation),
        )
        s.event(
            operation,
            "billing reconciled",
            s.put({"cost_nusd": amount, "receipt": receipt}),
        )


@dataclass(frozen=True)
class Campaign:
    plan: str
    cap: int
    role: str
    parent: str | None
    turn: int
    attempt: int
    max_calls: int
    max_retries: int
    cohort: str | None = None


def headroom(s, bound, plan=None, cap=None):
    """Advisory outside reserve(). Never use a preview to authorize a call."""
    path = s.root / "budget.json"
    caps = parse(path.read_bytes()) if path.exists() else {}
    b = balance(s)
    held = b["reserved_nusd"]
    available = {
        "per_job": integer(caps.get("per_job_nusd", 0)),
        "daily": integer(caps.get("daily_nusd", 0)) - b["today_nusd"] - held,
        "total": integer(caps.get("total_nusd", 0)) - b["spent_nusd"] - held,
    }
    if cap is not None:
        b["plan_committed_nusd"] = campaign_cost(s, plan) if plan else 0
        available["plan"] = cap - b["plan_committed_nusd"]
    binding = min(available, key=available.get)
    shortage = max(0, bound - available[binding])
    breach = bool(s.sql("SELECT 1 FROM model_calls WHERE breach").fetchone())
    return dict(
        **b,
        available_nusd=available,
        binding=binding,
        required_nusd=bound,
        shortfall_nusd=shortage,
        breach=breach,
        fits=not shortage and not breach,
    )


class BudgetRefusal(PermissionError):
    def __init__(self, view):
        self.view = view
        kind = "research plan" if view["binding"] == "plan" else "model"
        super().__init__(f"{kind} spending limit reached {view}")


def admit(s, bound, campaign=None):
    if not bound:
        return
    shift.check_api(s.root, bound)
    view = headroom(
        s,
        bound,
        campaign.plan if campaign else None,
        campaign.cap if campaign else None,
    )
    if view["breach"]:
        raise PermissionError("provider exceeded its declared limits")
    if not view["fits"]:
        raise BudgetRefusal(view)


def campaign_cost(s, plan):
    return s.sql(
        """SELECT coalesce(sum(coalesce(m.cost,m.bound)),0)
           FROM model_calls m JOIN history h ON h.attempt=m.id
           WHERE h.outcome='started' AND h.direction=?""",
        ("research " + plan,),
    ).fetchone()[0]


def cohort_limit(s, key, plan, role=None):
    frozen = s.read(key)
    independent = role == "independent" and frozen.get("purpose") == INDEPENDENT_BATCH
    ceiling = MAX_INDEPENDENT_WORKERS if independent else MAX_COHORT_WORKERS
    workers = integer(frozen.get("workers"), 1, ceiling)
    if plan not in {c["plan"] for c in frozen["plans"]}:
        raise PermissionError("plan outside approved parallel cohort")
    return workers


class PeerReservation(Exception):
    """A live, same-cohort reservation temporarily consumes shared headroom."""


def _adjust_slots(s, cohort, result):
    """Called inside settlement, so every process sees the same throttle."""
    row = s.sql("SELECT * FROM cohort_throttle WHERE cohort=?", (cohort,)).fetchone()
    status = result.get("http_status")
    if not row and status not in (401, 402, 403, 429, 503):
        return
    ceiling = s.read(cohort)["workers"]
    slots, resume, successes, blocked = tuple(row)[1:] if row else (ceiling, 0, 0, None)
    now = s.clock()
    if blocked:
        return
    if status in (401, 402, 403):
        blocked = status
    elif status in (429, 503):
        # Simultaneous rejections from a single burst count as one decrease.
        if now >= resume:
            slots = max(1, slots // 2)
        resume = max(resume, now + max(1, result.get("retry_seconds", 30)))
        successes = 0
    elif now >= resume and "error" not in result and slots < ceiling:
        successes += 1
        if successes >= slots:
            slots += 1
            successes = 0
    else:
        return
    s.sql(
        "INSERT OR REPLACE INTO cohort_throttle VALUES(?,?,?,?,?)",
        (cohort, slots, resume, successes, blocked),
    )


def reserve(s, operation, inputs, provider, *, campaign=None):
    with s.transaction():
        if s.sql("SELECT 1 FROM model_calls WHERE id=?", (operation,)).fetchone():
            raise RuntimeError("operation already dispatched")
        if s.sql("SELECT paused FROM control").fetchone()[0]:
            raise PermissionError("paused")
        cfg = history.config(s)
        if (cfg["lease"] and cfg["expiry"] > s.clock()) or s.sql(
            "SELECT 1 FROM jobs WHERE state='running'"
        ).fetchone():
            raise RuntimeError("lab slot occupied")
        cohort = campaign.cohort if campaign else None
        peers = history.active_cohort(s, s.clock())
        limit = cohort_limit(s, cohort, campaign.plan, campaign.role) if cohort else 1
        if len(peers) >= limit or any(
            row["cohort"] != cohort or row["plan"] == campaign.plan for row in peers
        ):
            raise RuntimeError("lab slot occupied")
        if cohort:
            gate = s.sql(
                "SELECT * FROM cohort_throttle WHERE cohort=?", (cohort,)
            ).fetchone()
            if gate:
                if gate["blocked_http"]:
                    raise PermissionError(
                        f"cohort blocked by HTTP {gate['blocked_http']}"
                    )
                if gate["resume_at"] > s.clock() or len(peers) >= gate["slots"]:
                    raise PeerReservation
        try:
            admit(s, provider.bound, campaign)
        except BudgetRefusal as exc:
            if not peers or not cohort:
                raise
            # Wait only when settlement could free enough shared headroom.
            bound = sum(row["bound"] for row in peers)
            available = exc.view["available_nusd"]
            if (
                min(
                    available["plan"],
                    available["per_job"],
                    available["daily"] + bound,
                    available["total"] + bound,
                )
                < provider.bound
            ):
                raise
            raise PeerReservation from exc
        if campaign:
            count, retries = s.sql(
                "SELECT count(*),count(*) FILTER (WHERE attempt>1) FROM research_attempts WHERE plan=?",
                (campaign.plan,),
            ).fetchone()
            if count >= campaign.max_calls:
                raise PermissionError("research call limit")
            if campaign.attempt != 1:
                prior = s.sql(
                    """SELECT operation, decision FROM research_attempts
                       WHERE plan=? AND turn=? AND attempt=1""",
                    (campaign.plan, campaign.turn),
                ).fetchone()
                if (
                    campaign.attempt != 2
                    or retries >= campaign.max_retries
                    or not prior
                    or tuple(prior) != (campaign.parent, "retry")
                ):
                    raise PermissionError("retry not authorized")
        expiry = s.clock() + provider.timeout + 30
        if not cohort:
            s.sql("UPDATE workflow SET lease=?,expiry=?", (operation, expiry))
        s.sql(
            "INSERT INTO model_calls(id,inputs,bound) VALUES(?,?,?)",
            (operation, inputs, provider.bound),
        )
        if cohort:
            s.sql(
                "INSERT INTO cohort_leases VALUES(?,?,?,?)",
                (operation, cohort, campaign.plan, expiry),
            )
        if campaign:
            s.sql(
                """INSERT INTO research_attempts
                     (plan,turn,attempt,operation,role,max_tokens,parent)
                     VALUES(?,?,?,?,?,?,?)""",
                (
                    campaign.plan,
                    campaign.turn,
                    campaign.attempt,
                    operation,
                    campaign.role,
                    provider.max_tokens,
                    campaign.parent,
                ),
            )
        history.start(
            s,
            operation,
            campaign.role if campaign else "review",
            inputs,
            direction="research " + campaign.plan
            if campaign
            else "verifier calibration",
            parent=campaign.parent if campaign else None,
            actor=provider.model,
            token=operation,
        )


def settle(s, operation, result, cost, breach=False):
    with s.transaction():
        live = history.config(s)
        peer = s.sql(
            "SELECT expiry,cohort FROM cohort_leases WHERE operation=?", (operation,)
        ).fetchone()
        valid = (
            peer[0] > s.clock()
            if peer
            else (live["lease"] == operation and live["expiry"] > s.clock())
        )
        if not valid:
            result = {**result, "error": "expired"}
        evidence = s.put(result)
        changed = s.sql(
            """UPDATE model_calls SET result=?, cost=?, settled=?, breach=?
                         WHERE id=? AND result IS NULL""",
            (evidence, cost, s.clock(), breach, operation),
        )
        if not changed.rowcount:
            raise RuntimeError("duplicate settlement")
        history.outcome(s, operation, result.get("error", "success"), evidence)
        if peer:
            _adjust_slots(s, peer["cohort"], result)
        s.sql("DELETE FROM cohort_leases WHERE operation=?", (operation,))
        s.sql("UPDATE workflow SET lease=NULL,expiry=NULL WHERE lease=?", (operation,))
        return result


def call(s, operation, provider, payload, key, *, campaign=None):
    inputs = s.put(payload)
    row = s.sql("SELECT * FROM model_calls WHERE id=?", (operation,)).fetchone()
    if row:
        if row["inputs"] != inputs:
            raise ValueError("operation inputs changed")
        if not row["result"]:
            raise RuntimeError("unresolved dispatch, no automatic retry")
        return s.read(row["result"])

    while True:
        try:
            reserve(s, operation, inputs, provider, campaign=campaign)
            break
        except PeerReservation:
            # No reservation or network request has occurred. Recheck pause,
            # lease expiry, charges and caps in a new transaction.
            time.sleep(0.2)
    result = {}
    cost = None if provider.bound else 0
    breach = False
    try:
        data = provider.post(payload, key)
        if data["model"] != provider.model:
            # A substituted model may have a different tariff. Hold the full bound.
            breach = bool(provider.bound)
            raise ValueError("unexpected model")
        result["model"] = data["model"]
        try:
            usage = provider.usage(data)
        except (KeyError, TypeError, ValueError, AttributeError):
            # Keep only numeric billing fields to help reconcile an unfamiliar format.
            raw = data.get("usage")
            if isinstance(raw, dict):
                result["unverified_tokens"] = {
                    k: raw[k]
                    for k in ("total_tokens", "prompt_tokens", "completion_tokens")
                    if type(raw.get(k)) is int
                }
            raise
        result["usage"] = usage
        cost = usage["cost_nusd"]
        if provider.bound and (
            usage["input_tokens"] > provider.input_limit
            or usage["output_tokens"] > provider.output_limit
            or usage["input_tokens"] + usage["output_tokens"] > provider.context_limit
        ):
            breach = True
            raise ValueError("provider ceiling exceeded")
        (choice,) = data["choices"]
        reason = choice.get("finish_reason")
        if reason in (
            "length",
            "stop",
            "content_filter",
            "tool_calls",
            "function_call",
        ):
            result["finish_reason"] = reason
        else:
            result["finish_reason"] = "unknown"
        if (
            reason != "stop"
            or choice["message"].get("tool_calls")
            or not isinstance(choice["message"]["content"], str)
        ):
            raise ValueError("incomplete answer")
        result["text"] = choice["message"]["content"]
    except TimeoutError:
        result["error"] = "timeout"
    except HTTPStatusError as exc:
        result.update(error="failed", http_status=exc.status)
        if exc.status in (429, 503) and exc.retry_seconds is not None:
            result["retry_seconds"] = exc.retry_seconds
    except (
        OSError,
        http.client.HTTPException,
        KeyError,
        TypeError,
        ValueError,
        AttributeError,
        RecursionError,
    ):
        # Never retain HTTP headers, response bodies on errors or exception details.
        result["error"] = "failed"
    return settle(s, operation, result, cost, breach)
