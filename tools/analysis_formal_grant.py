"""One bounded downstream batch for formal checks of vetted real-analysis candidates."""
from contextlib import closing
from dataclasses import asdict
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import time

from tools import analysis_transport as transport
import budget_policy
import funding
from lab import history, model_calls, shift
from lab.providers import parse
from lab.store import Store, digest, encode
from tools import analysis_formal_protocol as protocol
from tools import astra_access, astra_budget as api, growth_study as study

POINTER = "analysis-formal.json"
LOCK = "analysis-formal.lock"
GRANT = "analysis-formal-v1"
CAP = 360_000_000_000
CANDIDATES = 240
STAGES = ("formalize", "repair")
MAX_CALLS = CANDIDATES * len(STAGES)
WORKERS = 30
RATE = study.RATE


def _plan(start, end):
    source = protocol.source()
    questions = protocol.plan()
    if (not isinstance(source, str) or not api.ID.fullmatch(source)
            or not isinstance(questions, list) or len(questions) != 8
            or not all(isinstance(q, str) and q.strip() and not api.PRIVATE.search(q) for q in questions)
            or len(set(questions)) != 8 or RATE.model != "gpt-6.3-astra"
            or RATE.bound * MAX_CALLS > CAP):
        raise ValueError("invalid formalization grant")
    return dict(title="GPT-6.3 Astra · 实分析有限观测候选的形式化核验", start=start, expires=end,
                source=source, questions=questions, candidates=CANDIDATES, stages=list(STAGES),
                goal="仅处理两批各至多 120 个通过前置核验的候选。至多 240 份形式化草稿，实际编译失败后各可修复一次。",
                stop="每项每阶段至多一次。编译成功或未提供失败回执不派修复。计费异常、通信失败、限流或到期停派。",
                basis="沿用上游已复核材料，最多 30 路并行。估算按 30 次各输入 2000、输出 4000 词元至 480 次满额。",
                estimate=[30*(2000*RATE.input_nusd + 4000*RATE.output_nusd), MAX_CALLS * RATE.bound],
                shift=api._shift(), cap=CAP, workers=WORKERS, max_calls=MAX_CALLS,
                provider=asdict(RATE), bound=RATE.bound, destination="https://" + api.HOST + api.PATH,
                reasoning_effort="max", service_tier="default", store=False, tools=[],
                controller=[digest(Path(f).read_bytes())
                            for f in (__file__, protocol.__file__, study.__file__, api.__file__, transport.__file__)])


def _caps():
    return dict(total_nusd=CAP, daily_nusd=CAP, per_job_nusd=RATE.bound)


def _cohort(key, put):
    slots = [dict(plan=put(dict(grant=key, slot=i))) for i in range(WORKERS)]
    return dict(workers=WORKERS, plans=slots, purpose=model_calls.INDEPENDENT_BATCH)


def activate(start, end):
    """Freeze and claim one independent batch. No credential or network access."""
    root = shift.LAB / "funding"
    pointer = shift.LAB / POINTER
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (root.resolve() != root or os.path.lexists(pointer) or any(root.glob("*/" + LOCK))
                or study._stopped()):
            raise PermissionError("Astra formalization grant unavailable or already provisioned")
        envelope = api._shift()
        now = time.time()
        if not (type(start) is int and type(end) is int and end - start <= 86400
                and envelope["start"] <= start <= now < end <= envelope["end"]):
            raise shift.Limit("invalid Astra formalization grant window")
        plan = _plan(start, end)
        key = digest(encode(plan))
        receipt = budget_policy.receipt(dict(plan, state="pending"), cloud=False)
        decision = dict(receipt, key=key, cap=CAP, state="approved", auto_start=True, time=now, expires=end)
        folder = root / key
        folder.mkdir(mode=0o700)
        funding.save(folder / "plan.json", plan)
        (folder / LOCK).touch(mode=0o600, exist_ok=False)
        shift.claim(folder, CAP)
        if api._shift(key, CAP) != envelope:
            raise shift.Limit("shift changed")
        s = Store(folder / "trial")
        with closing(s.db):
            cohort = s.put(_cohort(key, s.put))
            s.freeze(GRANT, dict(decision=decision, cohort=cohort))
            s.sql("""CREATE TRIGGER analysis_formal_only BEFORE INSERT ON model_calls
                     WHEN NEW.id IS NOT analysis_formal_operation()
                     BEGIN SELECT RAISE(ABORT, 'wrong controller'); END""")
            funding.save(s.root / "budget.json", _caps())
        funding.save(folder / "decision.json", decision)
        funding.save(pointer, key)
        return key


def _authorize(s, key, plan, grant):
    folder = s.root.parent
    decision = grant["decision"]
    now = time.time()
    if not (not study._stopped() and funding.read(shift.LAB / POINTER) == key
            and funding.read(folder / "plan.json") == plan
            and s.claim(GRANT)["spec"] == digest(encode(grant))
            and s.read(grant["cohort"]) == _cohort(key, lambda value: digest(encode(value)))
            and funding.read(folder / "decision.json") == decision
            and decision["key"] == key and decision["state"] == "approved" and decision["cap"] == CAP
            and decision["exclusive_limit_usd"] == budget_policy.LIMIT_USD
            and decision["authorized_usd"] == CAP / 1e9
            and decision["automatic"] is True and decision["auto_start"] is True
            and plan["start"] <= decision["time"] <= now < plan["expires"] == decision["expires"]
            and digest(encode(plan)) == key and plan == _plan(plan["start"], plan["expires"])
            and plan["shift"] == api._shift(key, CAP)
            and funding.read(s.root / "budget.json") == _caps()):
        raise PermissionError("inactive Astra formalization grant")
    shift.check(folder, CAP)


def operation(i, stage):
    if not (type(i) is int and 0 <= i < CANDIDATES and type(stage) is str and stage in STAGES):
        raise ValueError("invalid formalization operation")
    return digest(encode([GRANT, i, stage]))


def _body(i, stage, folder):
    # The frozen protocol validates the upstream receipt and the exact compiler
    # failure for this candidate before it can produce a repair request.
    body = protocol.body(i, stage, folder)
    if type(body) is not bytes or len(body) > RATE.input_limit - 1024:
        raise ValueError("invalid formalization input")
    request = parse(body)
    if not isinstance(request, dict) or type(request.get("max_output_tokens")) is not int:
        raise ValueError("invalid formalization envelope")
    for key in ("instructions", "input"):
        text = request.pop(key)
        if not isinstance(text, str) or not text.strip() or api.PRIVATE.search(text):
            raise ValueError("invalid formalization text")
    if request.get("stream") is not True or request != dict(stream=True, model=RATE.model, service_tier="default", store=False, tools=[], tool_choice="none",
                       max_output_tokens=RATE.max_tokens, reasoning={"effort": "max"},
                       text={"format": {"type": "json_object"}}) or request["store"] is not False:
        raise ValueError("invalid formalization request")
    return body


def _campaign(s, cohort):
    peers = history.active_cohort(s, s.clock())
    count = s.sql("SELECT count(*) FROM model_calls").fetchone()[0]
    if count >= MAX_CALLS or len(peers) >= WORKERS:
        raise PermissionError("no slot")
    # A paid answer rejected by the protocol affects its descendants only.
    # Missing settlement beyond a live lease or any billing breach stops all work.
    if s.sql("""SELECT 1 FROM model_calls m LEFT JOIN cohort_leases l ON l.operation=m.id
                WHERE m.breach OR (m.cost IS NULL AND (l.expiry IS NULL OR l.expiry<=?))
                LIMIT 1""", (s.clock(),)).fetchone():
        raise PermissionError("formalization halted")
    busy = {peer["plan"] for peer in peers}
    slot = next(p["plan"] for p in s.read(cohort)["plans"] if p["plan"] not in busy)
    return model_calls.Campaign(slot, CAP, "independent", None, count+1, 1, MAX_CALLS, 0, cohort)


def call(i, stage):
    """Reserve exactly once before dispatch. No network access during replay."""
    reserved = False
    try:
        task_id = operation(i, stage)
        pointer = shift.LAB / POINTER
        if pointer.is_symlink():
            return api._response("blocked")
        key = funding.read(pointer)
        folder, plan = funding.load(shift.LAB / "funding", key)
        work = folder / "trial"
        if (work.resolve() != work or not (work / "lab.db").is_file() or (work / "lab.db").is_symlink()
                or not (folder / LOCK).is_file() or (folder / LOCK).is_symlink()):
            return api._response("blocked")
        body = _body(i, stage, folder)
        proof = dict(request_sha256=digest(body), grant=key)
        if stage == "repair":
            first = dict(request_sha256=digest(_body(i, "formalize", folder)), grant=key)
        s = Store(work)
        with closing(s.db):
            lookup = "SELECT * FROM model_calls WHERE id=?"
            with (folder / LOCK).open("r") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                grant = s.read(s.claim(GRANT)["spec"])
                _authorize(s, key, plan, grant)
                if stage == "repair":
                    row = s.sql(lookup, (operation(i, "formalize"),)).fetchone()
                    if not row or api._replay(s, row, first)["state"] != "done":
                        return api._response("blocked")
                    receipt = s.read(row["result"])
                    if (receipt.get("model") != RATE.model or row["bound"] != RATE.bound
                            or not 0 <= row["cost"] <= RATE.bound
                            or receipt["usage"]["cost_nusd"] != row["cost"]):
                        return api._response("blocked")
                prior = s.sql(lookup, (task_id,)).fetchone()
                if prior:
                    return api._replay(s, prior, proof)
                if s.sql("SELECT 1 FROM model_calls WHERE inputs=?", (digest(encode(proof)),)).fetchone():
                    return api._response("blocked")
                campaign = _campaign(s, grant["cohort"])
                if s.sql("SELECT paused FROM control").fetchone()[0]:
                    return api._response("blocked")
                try:
                    secret = astra_access.read_key()
                    if not secret or secret.encode() in body or not re.fullmatch(r"[!-~]+", secret):
                        raise ValueError("invalid credentials")
                except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
                    s.pause(True)
                    return api._response("blocked")
                s.db.create_function("analysis_formal_operation", 0, lambda: task_id)
                model_calls.reserve(s, task_id, s.put(proof), RATE, campaign=campaign)
                reserved = True
                _authorize(s, key, plan, grant)
            try:
                result, cost, breach = transport._request(body, secret, folder, task_id)
            except (OSError, RuntimeError, ValueError, TypeError):
                result, cost, breach = dict(error="unverified response"), None, True
            if cost is None or breach or type(cost) is not int or not 0 <= cost <= RATE.bound:
                cost, breach = None, True
            model_calls.settle(s, task_id, result, cost, breach)
            return api._replay(s, s.sql(lookup, (task_id,)).fetchone(), proof)
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, TypeError, AttributeError,
            ImportError, sqlite3.Error, model_calls.PeerReservation):
        return api._response("held" if reserved else "blocked")
