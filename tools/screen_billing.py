"""Stage-specific pricing and authorization for new independent screening jobs.

The original whole-hypothesis controller stays intact for outstanding v1
approvals. Both versions use the same grant identity and no-replay ledger.
A signed screen tariff selects the new route, never a prompt or a retry.
"""

import fcntl
import os
import re
import time
from contextlib import closing
from dataclasses import asdict, replace
from importlib import util
from pathlib import Path

import budget_policy
import funding
from lab import mission, model_calls, shift
from lab.providers import integer, parse
from lab.store import Store, digest, encode
from tools import astra_access, english_topics, growth_study, pursuit
from tools import pool_billing as legacy
from tools.pool_billing import (
    ERRORS,
    GRANT,
    RATE,
    _allowance,
    _caps,
    _decision,
    _operation,
    _pointer,
    _Reader,
    _require,
    _response,
    _trial,
)

expires = legacy.expires

SCREEN = replace(
    RATE,
    model="gpt-5.4-mini-2026-03-17",
    input_nusd=750,
    cached_nusd=75,
    cache_write_nusd=750,
    output_nusd=4500,
)
EFFORT = "high"


def _price(inp, out, read):
    return (
        (inp - read) * SCREEN.input_nusd
        + read * SCREEN.cached_nusd
        + out * SCREEN.output_nusd
    )


def check_price(usage, cost):
    inp = integer(usage["input_tokens"], 1, SCREEN.input_limit)
    out = integer(usage["output_tokens"], 0, SCREEN.max_tokens)
    read = integer(usage["cached_tokens"], 0, inp)
    integer(usage["cache_write_tokens"], 0, inp - read)
    _require(_price(inp, out, read) == integer(usage["cost_nusd"]) == cost)


def _usage(data):
    """Mini uses standard input pricing for uncached tokens."""
    _require(
        data["model"] == SCREEN.model
        and data["service_tier"] == "default"
        and not data.get("tools")
        and data.get("store") is not True
        and (data.get("prompt_cache_options") or {}).get("ttl", "30m") == "30m"
    )
    usage = data["usage"]
    inp = integer(usage["input_tokens"], 1, SCREEN.input_limit)
    out = integer(usage["output_tokens"], 0, SCREEN.max_tokens)
    _require(integer(usage["total_tokens"]) == inp + out)
    details = usage["input_tokens_details"]
    read = integer(details["cached_tokens"], 0, inp)
    write = integer(details.get("cache_write_tokens", 0), 0, inp - read)
    return {
        "input_tokens": inp,
        "output_tokens": out,
        "cached_tokens": read,
        "cache_write_tokens": write,
        "cost_nusd": _price(inp, out, read),
    }


def _screen_transport():
    # As in lean_pool_billing, isolate the SSE parser. Do not mutate the
    # tariff of other stages that are streaming concurrently.
    spec = util.spec_from_file_location(__name__ + "_stream", legacy.transport.__file__)
    stream = util.module_from_spec(spec)
    spec.loader.exec_module(stream)

    class MiniAPI:
        _usage = staticmethod(_usage)

        def __getattr__(self, name):
            return getattr(legacy.api, name)

    stream.RATE = SCREEN
    stream.api = MiniAPI()
    return stream


mini_transport = _screen_transport()


def _controllers():
    return legacy._controllers() + [
        digest(Path(path).read_bytes()) for path in (__file__, english_topics.__file__)
    ]


LOADED = _controllers()


def _limit(depth):
    return legacy._limit(depth) - RATE.bound + SCREEN.bound


def rate_for(plan, stage):
    """Resolve both historical and mixed tariffs from the signed invoice."""
    if "screen_provider" not in plan:
        _require(plan["cap"] == legacy._limit(plan["depth"]))
        return RATE
    _require(
        plan["screen_provider"] == asdict(SCREEN)
        and plan["screen_effort"] == EFFORT
        and plan["provider"] == asdict(RATE)
        and plan["screen_bound"] == SCREEN.bound
        and plan["cap"] == _limit(plan["depth"])
    )
    return SCREEN if stage == "screen" else RATE


def _plan(uid, question, connection, stop, depth, start, basis):
    _require(
        re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", uid)
        and all(english_topics._safe(v) for v in (question, connection, stop, basis))
    )
    focus = mission.focus(0)
    _require(not focus["plans"] or focus["remaining"])
    window = _allowance()
    end = min(start + legacy.TTL, window.get("end", start + legacy.TTL))
    plan = {
        "language": "en",
        "title": "P vs NP research and independent review",
        "uid": uid,
        "depth": depth,
        "seed_basis": basis,
        "questions": [question],
        "proof_scope": {
            "goal": mission.GOAL,
            "question": question,
            "connection": connection,
            "stop": stop,
            "reviewed_at": focus["reviewed_at"],
        },
        "goal": connection,
        "stop": stop
        + " Stop on invalid inputs, duplicates, errors or exhausted funds. Review a decisive answer once.",
        "basis": "Estimate 1,000 input and 6,000 output tokens per call across proposal, screening, research and final review.",
        "start": start,
        "expires": end,
        "shift": window,
        "workers": 1,
        "max_calls": depth + 3,
        "provider": asdict(RATE),
        "bound": RATE.bound,
        "destination": "https://" + legacy.api.HOST + legacy.api.PATH,
        "reasoning_effort": "max",
        "service_tier": "default",
        "store": False,
        "tools": [],
        "screen_reject_at": english_topics.SCREEN_REJECT_AT,
    }
    _require(LOADED == _controllers())
    cap = _limit(depth)
    estimate = sum(
        1000 * r.input_nusd + 6000 * r.output_nusd
        for r in [RATE] * (depth + 2) + [SCREEN]
    )
    return dict(
        plan,
        controller=LOADED,
        cap=cap,
        screen_provider=asdict(SCREEN),
        screen_effort=EFFORT,
        screen_bound=SCREEN.bound,
        estimate=[estimate, cap],
    )


def request_body(prompt, rate, *, english=False):
    if english:
        _require(rate in (RATE, SCREEN) and english_topics._safe_payload(prompt))
        body = encode(
            {
                "model": rate.model,
                "reasoning": {"effort": EFFORT if rate == SCREEN else "max"},
                "stream": True,
                "service_tier": "default",
                "store": False,
                "tools": [],
                "tool_choice": "none",
                "max_output_tokens": rate.max_tokens,
                "text": {"format": {"type": "json_object"}},
                "instructions": english_topics.SYSTEM,
                "input": encode(dict(prompt, format="JSON")).decode(),
            }
        )
        _require(
            len(body) <= rate.input_limit - 1024
            and not legacy.api.PRIVATE.search(body.decode())
        )
        return body
    original = legacy._body(prompt)
    if rate == RATE:
        return original
    _require(rate == SCREEN)
    body = encode(
        dict(parse(original), model=SCREEN.model, reasoning={"effort": EFFORT})
    )
    _require(len(body) <= SCREEN.input_limit - 1024)
    return body


def read_receipt(s, op, proof, rate, *, english=False):
    if rate == RATE and not english:
        return legacy._read(s, op, proof)
    _require(rate in (RATE, SCREEN))
    row = s.sql("SELECT * FROM model_calls WHERE id=?", (op,)).fetchone()
    if row is None:
        return _response("unsent", op)
    if proof is not None:
        _require(row["inputs"] == digest(encode(proof)))
    cost = row["cost"]
    if cost is None or row["breach"]:
        return _response("held", op, cost=cost)
    result = s.read(row["result"])
    if rate == SCREEN:
        check_price(result["usage"], cost)
    _require(
        row["bound"] == rate.bound
        and 0 <= cost <= rate.bound
        and result["model"] == rate.model
        and result["usage"]["cost_nusd"] == cost
    )
    if "error" in result or not result.get("text"):
        return _response("failed", op, cost=cost)
    answer = parse(result["text"])
    if (
        type(answer) is not dict
        or set(answer) != {"claim", "proof", "limit"}
        or not all(
            (english_topics._safe if english else pursuit._safe)(v)
            for v in answer.values()
        )
    ):
        return _response("failed", op, cost=cost)
    return _response("done", op, answer, cost)


def ready(depth=4):
    try:
        cap = _limit(depth)
        window = _allowance()
        now = time.time()
        focus = mission.focus(now)
        return bool(
            not growth_study._stopped()
            and LOADED == _controllers()
            and (not focus["plans"] or focus["remaining"])
            and (
                "end" not in window
                or (
                    now + RATE.timeout < window["end"]
                    and not shift._over_limit(shift.active(), cap)
                )
            )
            and budget_policy.eligible({"state": "pending", "cap": cap}, cloud=False)
        )
    except ERRORS:
        return False


def activate(uid, question, connection, stop, depth=4, *, basis):
    """Claim once. Re-entry with identical inputs only returns the original key."""
    root = shift.LAB / "funding"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = _pointer(uid)
    marker.parent.mkdir(mode=0o700, exist_ok=True)
    _require(root.resolve() == root and marker.resolve() == marker)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if marker.exists():
            key = funding.read(marker)
            path, plan = funding.load(root, key)
            link = plan["proof_scope"]
            _require(
                (
                    plan["uid"],
                    link["question"],
                    link["connection"],
                    link["stop"],
                    plan["depth"],
                )
                == (uid, question, connection, stop, depth)
                and plan["seed_basis"] == basis
                and funding.read(path / "decision.json")["key"] == key
            )
            return key
        _require(ready(depth))
        now = time.time()
        plan = _plan(uid, question, connection, stop, depth, int(now), basis)
        _require(now + RATE.timeout < plan["expires"])
        key = digest(encode(plan))
        decision = _decision(plan, key, now)
        folder = root / key
        folder.mkdir(mode=0o700)
        funding.save(folder / "plan.json", plan)
        # Install the unique reference before any claim. Partial approvals
        # are quarantined instead of reissued after a restart.
        funding.save(marker, key)
        shift.claim(folder, plan["cap"])
        _require(plan["shift"] == _allowance())
        shift.check(folder, plan["cap"])
        (folder / "pool.lock").touch(mode=0o600, exist_ok=False)
        s = Store(folder / "trial")
        with closing(s.db):
            s.freeze(GRANT, decision)
            s.sql("""CREATE TRIGGER pool_only BEFORE INSERT ON model_calls
                WHEN NEW.id IS NOT pool_operation()
                BEGIN SELECT RAISE(ABORT, 'wrong controller'); END""")
            funding.save(s.root / "budget.json", _caps(plan))
        funding.save(folder / "decision.json", decision)
        return key


def _authorize(s, key, plan):
    folder = s.root.parent
    link = plan["proof_scope"]
    decision = s.read(s.claim(GRANT)["spec"])
    now = time.time()
    _require(
        not growth_study._stopped()
        and not os.path.lexists(shift.LAB / "funding" / "retired-studies" / key)
        and funding.read(_pointer(plan["uid"])) == key
        and plan["start"]
        <= decision["time"]
        <= now
        < now + RATE.timeout
        < plan["expires"]
        and funding.read(folder / "decision.json")
        == decision
        == _decision(plan, key, decision["time"])
        and funding.read(folder / "plan.json")
        == plan
        == _plan(
            plan["uid"],
            link["question"],
            link["connection"],
            link["stop"],
            plan["depth"],
            plan["start"],
            plan["seed_basis"],
        )
        and funding.read(s.root / "budget.json") == _caps(plan)
        and not s.sql("SELECT paused FROM control").fetchone()[0]
    )
    shift.check(folder, plan["cap"])


def _check_stage(s, key, plan, stage, prompt):
    """Only a complete, settled prefix can authorize its next transition."""
    _require(plan.get("language") == "en")
    count = s.sql("SELECT count(*) FROM model_calls").fetchone()[0]
    _require(count < plan["max_calls"])
    if count == 0:
        _require(
            stage == "thinker"
            and set(prompt) == {"task", "question", "connection", "stop", "basis"}
            and prompt["basis"] == plan["seed_basis"]
            and prompt == english_topics.prompt("thinker", prompt)
            and all(
                prompt[k] == plan["proof_scope"][k]
                for k in ("question", "connection", "stop")
            )
        )
        return count
    stages = ["thinker", "screen"] + [f"research{i + 1}" for i in range(plan["depth"])]
    answers = []
    for prior in stages[:count]:
        receipt = read_receipt(
            s, _operation(key, prior), None, rate_for(plan, prior), english=True
        )
        _require(receipt["state"] == "done")
        answers.append(receipt["answer"])
    if count == 1:
        _require(
            stage == "screen"
            and prompt
            == english_topics.prompt(
                "screen",
                plan["proof_scope"],
                proposal=answers[0],
                existing=prompt.get("existing", []),
            )
        )
        return count
    _require(
        english_topics.validate("screen", answers[1], proposal=answers[0])["accepted"]
    )
    last = answers[-1]
    if count > 2 and (english_topics.decisive(last) or count == len(stages)):
        _require(
            stage == "review"
            and prompt
            == english_topics.prompt(
                "reviewer", plan["proof_scope"], proposal=answers[0], previous=last
            )
        )
    else:
        _require(
            stage == stages[count]
            and prompt
            == english_topics.prompt(
                "researcher",
                plan["proof_scope"],
                proposal=answers[0],
                previous=last if count > 2 else None,
                depth=plan["depth"],
                step=count - 1,
            )
        )
    return count


def recover(key, stage, prompt):
    """Recovery is evidence only. Never activate a grant or repeat an operation."""
    op = _operation(key, stage)
    try:
        folder, root, plan = _trial(key, stage)
        rate = rate_for(plan, stage)
        proof = {
            "grant": key,
            "request_sha256": digest(
                request_body(prompt, rate, english=plan.get("language") == "en")
            ),
        }
        s = _Reader(root)
        with closing(s.db):
            decision = s.read(s.claim(GRANT)["spec"])
            _require(
                decision == funding.read(folder / "decision.json")
                and decision["key"] == key
            )
            return read_receipt(
                s, op, proof, rate, english=plan.get("language") == "en"
            )
    except ERRORS:
        return _response("blocked", op)


def call(key, stage, prompt):
    """Reserve exactly once, send at most once, preserve unknown charges."""
    op = _operation(key, stage)
    reserved = False
    try:
        folder, root, plan = _trial(key, stage)
        if "screen_provider" not in plan:
            return legacy.call(key, stage, prompt)
        rate = rate_for(plan, stage)
        transport = mini_transport if rate == SCREEN else legacy.transport
        body = request_body(prompt, rate, english=plan.get("language") == "en")
        proof = {"grant": key, "request_sha256": digest(body)}
        with (folder / "pool.lock").open("r") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            s = Store(root)
            with closing(s.db):
                result = read_receipt(
                    s, op, proof, rate, english=plan.get("language") == "en"
                )
                if result["state"] != "unsent":
                    return result
                _authorize(s, key, plan)
                count = _check_stage(s, key, plan, stage, prompt)
                secret = astra_access.read_key()
                _require(secret and secret.encode() not in body)
                slot = s.put({"grant": key, "slot": 0})
                cohort = s.put(
                    {
                        "workers": 1,
                        "purpose": model_calls.INDEPENDENT_BATCH,
                        "plans": [{"plan": slot}],
                    }
                )
                campaign = model_calls.Campaign(
                    slot,
                    plan["cap"],
                    "independent",
                    None,
                    count + 1,
                    1,
                    plan["max_calls"],
                    0,
                    cohort,
                )
                s.db.create_function("pool_operation", 0, lambda: op)
                model_calls.reserve(s, op, s.put(proof), rate, campaign=campaign)
                reserved = True
                _authorize(s, key, plan)
                fcntl.flock(lock, fcntl.LOCK_UN)
                try:
                    receipt, cost, breach = transport._request(
                        body, secret, folder, op, retry_connect=True
                    )
                    if rate == SCREEN and breach is False:
                        check_price(receipt["usage"], cost)
                    if (
                        breach is not False
                        or type(cost) is not int
                        or not 0 <= cost <= rate.bound
                        or receipt["model"] != rate.model
                        or receipt["usage"]["cost_nusd"] != cost
                    ):
                        cost, breach = None, True
                except ERRORS:
                    receipt, cost, breach = (
                        {"error": "unverified response"},
                        None,
                        True,
                    )
                fcntl.flock(lock, fcntl.LOCK_EX)
                model_calls.settle(s, op, receipt, cost, breach)
                return read_receipt(
                    s, op, proof, rate, english=plan.get("language") == "en"
                )
    except ERRORS:
        return _response("held" if reserved else "blocked", op)
