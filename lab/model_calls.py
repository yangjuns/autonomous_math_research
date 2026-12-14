"""At most one billable dispatch per operation, including across controller restarts."""

import http.client

from . import history
from .providers import HTTPStatusError, integer, parse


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
        if cfg["lease"] == operation and cfg["expiry"] > s.clock():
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


def admit(s, bound):
    if not bound:
        return
    path = s.root / "budget.json"
    caps = parse(path.read_bytes()) if path.exists() else {}
    b = balance(s)
    held = b["reserved_nusd"] + bound
    if (
        bound > integer(caps.get("per_job_nusd", 0))
        or held + b["today_nusd"] > integer(caps.get("daily_nusd", 0))
        or held + b["spent_nusd"] > integer(caps.get("total_nusd", 0))
    ):
        raise PermissionError("model spending limit reached")
    if s.sql("SELECT 1 FROM model_calls WHERE breach").fetchone():
        raise PermissionError("provider exceeded its declared limits")


def reserve(s, operation, inputs, provider):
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
        admit(s, provider.bound)
        expiry = s.clock() + provider.timeout + 30
        s.sql("UPDATE workflow SET lease=?,expiry=?", (operation, expiry))
        s.sql(
            "INSERT INTO model_calls(id,inputs,bound) VALUES(?,?,?)",
            (operation, inputs, provider.bound),
        )
        history.start(
            s,
            operation,
            "review",
            inputs,
            direction="verifier calibration",
            actor=provider.model,
            token=operation,
        )


def settle(s, operation, result, cost, breach=False):
    with s.transaction():
        live = history.config(s)
        if live["lease"] != operation or live["expiry"] <= s.clock():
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
        s.sql("UPDATE workflow SET lease=NULL,expiry=NULL WHERE lease=?", (operation,))
        return result


def call(s, operation, provider, payload, key):
    inputs = s.put(payload)
    row = s.sql("SELECT * FROM model_calls WHERE id=?", (operation,)).fetchone()
    if row:
        if row["inputs"] != inputs:
            raise ValueError("operation inputs changed")
        if not row["result"]:
            raise RuntimeError("unresolved dispatch, no automatic retry")
        return s.read(row["result"])

    reserve(s, operation, inputs, provider)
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
        ):
            breach = True
            raise ValueError("provider ceiling exceeded")
        (choice,) = data["choices"]
        if (
            choice["finish_reason"] != "stop"
            or choice["message"].get("tool_calls")
            or not isinstance(choice["message"]["content"], str)
        ):
            raise ValueError("incomplete answer")
        result["text"] = choice["message"]["content"]
    except TimeoutError:
        result["error"] = "timeout"
    except HTTPStatusError as exc:
        result.update(error="failed", http_status=exc.status)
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
