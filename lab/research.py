"""Bounded, resumable research campaigns over immutable operator objectives."""

import fcntl
import subprocess
from dataclasses import asdict

from . import (
    formal,
    history,
    library,
    model_calls,
    proof_verifier,
    replay,
    research_agents,
    research_calls,
    research_sat,
    workflow,
)
from .pilot import MODEL
from .providers import Provider, integer
from .store import digest, encode


def plan(
    s,
    objective,
    provider,
    rounds,
    cap_nusd,
    reader=None,
    max_calls=None,
    brief=None,
    continue_from=None,
    max_retries=0,
    role_tokens=None,
    local_search=False,
    local_close=False,
):
    reader = reader or provider
    integer(rounds, 1, 12)
    integer(cap_nusd)
    if brief is not None:
        research_agents.validate_brief(brief)
    if not provider.bound or not reader.bound:
        raise ValueError("research requires hosted providers")
    if not isinstance(objective, dict):
        raise TypeError("expected an objective object")
    kind = objective.get("kind")
    fields = (
        {"kind", "question", "width"}
        if kind == "sat"
        else {"kind", "statement", "lean"}
    )
    if kind not in ("formal", "sat") or set(objective) != fields:
        raise ValueError(
            "expected sat question and width, or formal statement and lean"
        )
    for key in fields - {"kind", "width"}:
        research_agents._text(objective[key])
    checker = None
    if kind == "sat":
        integer(objective["width"], 3, 6)
        objective = {**objective, "definitions": MODEL}
    else:
        version = (
            proof_verifier.selected_version(s.root, None) or proof_verifier.BUILTIN
        )
        checker = proof_verifier.load(s.root, version).fingerprint
    recovery = research_calls.policy(provider, reader, role_tokens, max_retries)
    if type(local_search) is not bool or (local_search and kind != "sat"):
        raise ValueError("local search requires a SAT objective")
    if type(local_close) is not bool or (local_close and kind != "sat"):
        raise ValueError("local close requires a SAT objective")
    evidence = research_sat.policy(local_search) if kind == "sat" else None
    prefix = []
    if continue_from:
        prior = s.read(continue_from)
        if (
            prior.get("purpose") != "autonomous mathematics research v2"
            or prior.get("evidence") != evidence
            or prior.get("local_close", False) != local_close
            or prior["objective"] != objective
            or prior["checker"] != checker
            or prior["brief"] != brief
            or prior["rounds"] != rounds
        ):
            raise ValueError(
                "continuation requires the original objective, checker, brief, rounds and evidence policy"
            )
        links = [
            row[0]
            for row in s.sql(
                "SELECT record FROM research_steps WHERE plan=? ORDER BY seq",
                (continue_from,),
            )
        ]
        if not links or not s.read(links[-1]).get("failed"):
            raise ValueError("only a failed campaign can be continued")
        prefix = prior.get("prefix", []) + links[:-1]
    ceiling = 4 * rounds + int(brief is None) - len(prefix) - int(local_close)
    ceiling += min(ceiling, max_retries)
    max_calls = ceiling if max_calls is None else integer(max_calls, 1, ceiling)
    return {
        "purpose": "autonomous mathematics research v2",
        "recovery": recovery,
        "evidence": evidence,
        "local_close": local_close,
        "worst_case_nusd": max_calls * max(provider.bound, reader.bound),
        "root": str(s.root.resolve()),
        "controller": workflow.architecture(),
        "checker": checker,
        "objective": objective,
        "rounds": rounds,
        "max_calls": max_calls,
        "brief": brief,
        "continue_from": continue_from,
        "prefix": prefix,
        "reasoning_effort": "low for Gemini 4 Carbon, provider default otherwise",
        "cap_nusd": cap_nusd,
        "agents": asdict(provider),
        "reader": asdict(reader),
        "destinations": [provider.destination, reader.destination],
        "largest_reservation_nusd": max(provider.bound, reader.bound),
        "disclosure": "Agents receive the objective and campaign evidence including derived examples, review feedback and Lean diagnostics. Reader receives only the claim and numbered steps (SAT) or the statement and Lean proposition (formal).",
    }


def _load(s, key):
    manifest = s.read(key)
    objective = dict(manifest["objective"])
    objective.pop("definitions", None)
    if manifest.get("purpose") != "autonomous mathematics research v2":
        raise PermissionError("historical plan is read-only, inspect a new plan")
    current = plan(
        s,
        objective,
        Provider(**manifest["agents"]),
        manifest["rounds"],
        manifest["cap_nusd"],
        Provider(**manifest["reader"]),
        manifest["max_calls"],
        manifest["brief"],
        manifest["continue_from"],
        manifest["recovery"]["max_retries"],
        {role: tiers[0] for role, tiers in manifest["recovery"]["tokens"].items()},
        bool(manifest["evidence"] and manifest["evidence"]["generator"]),
        local_close=manifest.get("local_close", False),
    )
    if digest(encode(current)) != key:
        raise PermissionError("plan, root or controller changed, inspect a new plan")
    return current


def _steps(s, key, manifest):
    return [s.read(k) for k in manifest.get("prefix", [])] + [
        s.read(row[0])
        for row in s.sql(
            "SELECT record FROM research_steps WHERE plan=? ORDER BY seq", (key,)
        )
    ]


def status(s, key):
    manifest = s.read(key)
    records = _steps(s, key, manifest)
    latest = records[-1] if records else {}
    attempts = research_calls.ledger(s, key)
    steps = len(records) - len(manifest.get("prefix", []))
    pending = attempts[-1] if attempts and attempts[-1]["turn"] > steps else None
    blocked = s.sql(
        "SELECT detail FROM events WHERE job=? AND action='research blocked' ORDER BY id DESC LIMIT 1",
        (key,),
    ).fetchone()
    claims = {}
    for record in records:
        name = record.get("claim")
        if name and name not in claims:
            claims[name] = dict(
                s.sql("SELECT * FROM claims WHERE id=?", (name,)).fetchone()
            )
    return {
        "plan": key,
        "next": latest.get("next", "propose" if manifest.get("brief") else "director"),
        "stop": latest.get("stop"),
        "steps": steps,
        "calls": len(attempts),
        "attempts": attempts,
        "pending": pending["decision"] if pending else None,
        "last_refusal": s.read(blocked[0]) if blocked else None,
        "inherited": len(manifest.get("prefix", [])),
        "max_calls": manifest["max_calls"],
        "spent_or_reserved_nusd": model_calls.campaign_cost(s, key),
        "root_balance": model_calls.balance(s),
        "cap_nusd": manifest["cap_nusd"],
        "claims": claims,
        "records": records,
    }


def _freeze(s, key, objective, record):
    answer = record["answer"]
    formal_mode = objective["kind"] == "formal"
    name = f"research-{key}-" + ("target" if formal_mode else str(record["round"]))
    spec = {"prior": "unknown", "assumptions": [], "plan": key}
    if formal_mode:
        spec.update(
            statement=objective["statement"],
            lean=objective["lean"],
            definitions="Lean 4.19 Init",
            scope="operator-supplied target",
        )
    else:
        spec.update(
            statement=f"For all CNFs of width at most {objective['width']}, {answer['q']} * b ≤ {answer['p']} * h.",
            definitions=s.put(MODEL),
            scope="frozen CNF restriction model",
        )
    s.freeze(name, spec)
    record.update(claim=name, statement=spec["statement"])
    if "method" in answer:
        tool = {**answer["method"], "id": f"method-{record['operation']}"}
        record["tools"] = library.record(
            s, record["operation"], name, tools=[tool], applications=[], visible=set()
        )


def _commit_witness(s, proposal, record):
    witness = record["witness"]
    target = proposal["claim"]
    attempt = history.start(
        s,
        target,
        "replay",
        witness,
        parent=record["operation"],
        direction="research " + record["plan"],
        actor="local computation",
        target=target,
    )
    history.outcome(s, attempt, "refuted", witness, "replayed witness")
    s.sql(
        """UPDATE claims SET verdict='refuted',validation='replayed witness',
             evidence=? WHERE id=?""",
        (witness, target),
    )


def _prove(s, manifest, proposal, record):
    name = proposal["claim"]
    review = {
        "reviewer": record["operation"],
        "approved": True,
        "specs": [s.claim(name)["spec"]],
        "meaning": record["answer"]["explanation"],
        "model": manifest["reader"]["model"],
    }
    submission = {
        "author": proposal["operation"],
        "term": proposal["answer"]["term"],
        "premises": [],
        "review": review,
    }
    inputs = s.put({"claim": name, **submission})

    def checked():
        return s.sql(
            "SELECT * FROM proof_checks WHERE inputs=? ORDER BY seq DESC LIMIT 1",
            (inputs,),
        ).fetchone()

    # A crash can occur after the Lean transaction but before the role checkpoint.
    check = checked()
    if not check:
        try:
            formal.submit(
                s, name, **submission, expected_fingerprint=manifest["checker"]
            )
        except (ValueError, RuntimeError, subprocess.TimeoutExpired, OSError):
            if not checked():
                raise
        check = checked()
    receipt = s.read(check["receipt"])
    if receipt["fingerprint"] != manifest["checker"]:
        raise RuntimeError("formal verifier changed during run")
    record["proof"] = check["receipt"]
    record["lean"] = {"status": check["status"], "reason": receipt["reason"][:2000]}
    if check["status"] == "accepted":
        record.update(next=None, stop="formal proof accepted")


def _advance(s, manifest, records, record):
    role = record["role"]
    objective = manifest["objective"]
    answer = record["answer"]
    if role == "director":
        if record["round"] >= manifest["rounds"]:
            record.update(next=None, stop="round limit")
        elif answer["action"] == "stop":
            record.update(next=None, stop="director stopped")
        else:
            record["next"] = "repair" if answer["action"] == "repair" else "propose"
    elif role in ("propose", "repair"):
        _freeze(s, record["plan"], objective, record)
        previous = next((r for r in reversed(records) if "claim" in r), None)
        if previous:
            record["parent_operation"] = previous["operation"]
            record["parent_claim"] = previous["claim"]
        record["next"] = "challenge"
    elif role == "challenge":
        if "witness" in record:
            _commit_witness(s, records[-1], record)
        record["next"] = "director" if "witness" in record else "review"
    else:
        record["next"] = "director"
        if objective["kind"] == "formal" and answer["decision"] != "accept":
            record.update(next=None, stop="target meaning requires review")
        if objective["kind"] == "sat" and answer["decision"] == "accept":
            s.sql(
                """UPDATE claims SET verdict='candidate proof',validation='written review only',
                evidence=? WHERE id=? AND verdict='open'""",
                (s.put(record), records[-2]["claim"]),
            )
    # Close only after the final replayed witness or independent review.
    # Keep the original evidence record, with no synthetic model operation.
    if (
        manifest["local_close"]
        and record["next"] == "director"
        and record["round"] == manifest["rounds"]
    ):
        record.update(next=None, stop="round limit", closed_locally=True)


def _step(s, key, manifest, records, settings, cohort=None):
    if s.sql("SELECT paused FROM control").fetchone()[0]:
        raise PermissionError("paused")
    for r in records:
        if "claim" in r:
            s.claim(r["claim"])
    role = (
        records[-1]["next"]
        if records
        else ("propose" if manifest["brief"] else "director")
    )
    seq = len(records) - len(manifest["prefix"]) + 1
    if seq > manifest["max_calls"]:
        raise RuntimeError("research call limit")
    number = sum(r["role"] in ("propose", "repair") for r in records)
    fields = (
        "role",
        "round",
        "answer",
        "statement",
        "measurements",
        "coverage",
        "refuted_by",
        "lean",
    )
    attempts = [
        {**{k: r[k] for k in fields if k in r}, "refuted": "witness" in r}
        for r in records
    ]
    for item in attempts:
        if "measurements" in item:
            # Preserve raw answers privately. Pass the actual measurements forward.
            item["answer"] = {
                k: v for k, v in item["answer"].items() if k != "examples"
            }
            item["measurements"] = [
                {k: v for k, v in m.items() if k != "tree"}
                for m in item["measurements"]
            ]
    if manifest["brief"]:
        attempts.insert(
            0, {"role": "director", "round": 0, "answer": manifest["brief"]}
        )
    prompt = research_agents.prompt(
        manifest["objective"], role, manifest["rounds"] - number, attempts
    )
    provider = Provider(**manifest["reader" if role == "review" else "agents"])
    record = research_calls.dispatch(
        s, key, manifest, records, seq, role, provider, prompt, settings, cohort
    )
    if record is None:
        return None
    operation = record["operation"]
    record["round"] = number + (role in ("propose", "repair"))
    if manifest["evidence"] and not record.get("failed") and role != "review":
        research_sat.check(s, manifest, records, record, replay.check_violation)
    if (
        role == "review"
        and manifest["objective"]["kind"] == "formal"
        and record.get("answer", {}).get("decision") == "accept"
    ):
        _prove(s, manifest, records[-2], record)
    with s.transaction():
        if not record.get("failed"):
            if role in ("challenge", "review"):
                s.claim(records[-1 if role == "challenge" else -2]["claim"])
            if not record.get("stop"):
                _advance(s, manifest, records, record)
            if record["calls"] == manifest["max_calls"] and record["next"]:
                record.update(next=None, stop="call limit")
        research_calls.decide(
            s,
            record["operation"],
            "stop" if record.get("failed") else "commit",
            record.get("failure"),
        )
        ref = s.put(record)
        s.sql("INSERT INTO research_steps VALUES(?,?,?,?)", (key, seq, operation, ref))
        s.event(operation, "research " + role, ref)
    return record


def run(s, *, approve_plan, settings=None, one=False, approve_cohort=None):
    from .pilot import report

    if not approve_plan:
        raise PermissionError("approve the exact research plan before dispatch")
    key = approve_plan
    manifest = _load(s, key)
    if approve_cohort:
        model_calls.cohort_limit(s, approve_cohort, key)
    with (
        (s.root / "research.lock").open("a") as lock,
        (s.root / (key + ".lock")).open("a") as plan_lock,
    ):
        mode = fcntl.LOCK_SH if approve_cohort else fcntl.LOCK_EX
        fcntl.flock(lock, mode | fcntl.LOCK_NB)
        fcntl.flock(plan_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        records = _steps(s, key, manifest)
        while not records or records[-1]["next"]:
            try:
                record = _step(s, key, manifest, records, settings, approve_cohort)
            except PermissionError as exc:
                refusal = {
                    "reason": str(exc) if exc.errno is None else "permission denied",
                    "at": s.clock(),
                }
                if isinstance(exc, model_calls.BudgetRefusal):
                    refusal["budget"] = exc.view
                s.event(key, "research blocked", s.put(refusal))
                report(s)
                raise
            if record is not None:
                records.append(record)
            report(s)
            if one:
                break
    return status(s, key)
