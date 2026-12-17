"""Single-use independent grant for finite observations in real analysis."""
from contextlib import closing
from dataclasses import asdict
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import time

import budget_policy
import funding
from lab import history, model_calls, shift
from lab.providers import parse
from lab.store import Store, digest, encode
from tools import analysis_questions as protocol
from tools import astra_access, astra_budget as api, growth_study as study

POINTER = "analysis-questions.json"
LOCK = "analysis-questions.lock"
GRANT = "analysis-questions-v1"
CAP = 200_000_000_000
MAX_CALLS = 270
WORKERS = 120
RATE = study.RATE


def _plan(start, end):
    questions = protocol.plan()
    if (not isinstance(questions, list) or len(questions) != 30
            or not all(isinstance(q, str) and q.strip() and not api.PRIVATE.search(q) for q in questions)
            or len(set(questions)) != 30 or RATE.model != "gpt-6.3-astra"
            or RATE.bound * MAX_CALLS > CAP):
        raise ValueError("invalid analysis grant")
    return dict(title="GPT-6.3 Astra · 实分析有限观测独立提题与复核", start=start, expires=end,
                questions=questions, goal="仅研究实分析有限观测。30 路提题，至多 120 份推导及独立复核。",
                stop="每题每阶段各一次。无效回答停止该分支，计费异常、通信失败、限流或到期停止新派。不续批。",
                basis="上一批为 10 路独立推导。本批按 30 次各输入 500、输出 1000 词元至 270 次满额估算。",
                estimate=[30*(500*RATE.input_nusd + 1000*RATE.output_nusd), MAX_CALLS * RATE.bound],
                shift=api._shift(), cap=CAP, workers=WORKERS, max_calls=MAX_CALLS,
                provider=asdict(RATE), bound=RATE.bound, destination="https://" + api.HOST + api.PATH,
                reasoning_effort="max", service_tier="default", store=False, tools=[],
                controller=[digest(Path(f).read_bytes())
                            for f in (__file__, protocol.__file__, study.__file__, api.__file__)])


def _caps():
    return dict(total_nusd=CAP, daily_nusd=CAP, per_job_nusd=RATE.bound)


def activate(start, end):
    """Freeze and claim one independent batch. No credential or network access."""
    root = shift.LAB / "funding"
    pointer = shift.LAB / POINTER
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (root.resolve() != root or os.path.lexists(pointer) or any(root.glob("*/" + LOCK))
                or study._stopped()):
            raise PermissionError("Astra analysis grant unavailable or already provisioned")
        envelope = api._shift()
        now = time.time()
        if not (type(start) is int and type(end) is int and end - start <= 86400
                and envelope["start"] <= start <= now < end <= envelope["end"]):
            raise shift.Limit("invalid Astra analysis grant window")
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
            slots = [dict(plan=s.put(dict(grant=key, slot=i))) for i in range(WORKERS)]
            cohort = s.put(dict(workers=WORKERS, plans=slots, purpose=model_calls.INDEPENDENT_BATCH))
            s.freeze(GRANT, dict(decision=decision, cohort=cohort))
            s.sql("""CREATE TRIGGER analysis_questions_only BEFORE INSERT ON model_calls
                     WHEN NEW.id IS NOT analysis_questions_operation()
                     BEGIN SELECT RAISE(ABORT, 'wrong controller'); END""")
            funding.save(s.root / "budget.json", _caps())
        funding.save(folder / "decision.json", decision)
        funding.save(pointer, key)
        return key


def _authorize(s, key, plan, grant):
    folder = s.root.parent
    decision = grant["decision"]
    if not (not study._stopped() and funding.read(shift.LAB / POINTER) == key
            and funding.read(folder / "decision.json") == decision
            and decision["key"] == key and decision["state"] == "approved" and decision["cap"] == CAP
            and decision["exclusive_limit_usd"] == budget_policy.LIMIT_USD
            and decision["authorized_usd"] == CAP / 1e9
            and decision["automatic"] is True and decision["auto_start"] is True
            and plan["start"] <= time.time() < plan["expires"] == decision["expires"]
            and plan == _plan(plan["start"], plan["expires"])
            and plan["shift"] == api._shift(key, CAP)
            and funding.read(s.root / "budget.json") == _caps()):
        raise PermissionError("inactive Astra analysis grant")
    shift.check(folder, CAP)


def operation(i, stage):
    if not (type(i) is int and stage in ("propose", "derive", "verify")
            and 0 <= i < (30 if stage == "propose" else WORKERS)):
        raise ValueError("invalid analysis operation")
    return digest(encode([GRANT, i, stage]))


def _body(i, stage, folder):
    body = protocol.body(i, stage, folder)
    if type(body) is not bytes or len(body) > RATE.input_limit - 1024:
        raise ValueError("invalid analysis input")
    request = parse(body)
    for key in ("instructions", "input"):
        text = request.pop(key)
        if not isinstance(text, str) or not text.strip() or api.PRIVATE.search(text):
            raise ValueError("invalid analysis text")
    if request != dict(model=RATE.model, service_tier="default", store=False, tools=[], tool_choice="none",
                       max_output_tokens=RATE.max_tokens, reasoning={"effort": "max"},
                       text={"format": {"type": "json_object"}}) or request["store"] is not False:
        raise ValueError("invalid analysis request")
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
        raise PermissionError("analysis halted")
    busy = {peer["plan"] for peer in peers}
    slot = next(p["plan"] for p in s.read(cohort)["plans"] if p["plan"] not in busy)
    return model_calls.Campaign(slot, CAP, "independent", None, count+1, 1, MAX_CALLS, 0, cohort)


def call(i, stage):
    """Reserve exactly once before dispatch. No network access during replay."""
    reserved = False
    try:
        task_id = operation(i, stage)
        key = funding.read(shift.LAB / POINTER)
        folder, plan = funding.load(shift.LAB / "funding", key)
        work = folder / "trial"
        if work.resolve() != work or not (work / "lab.db").is_file() or (work / "lab.db").is_symlink():
            return api._response("blocked")
        body = _body(i, stage, folder)
        proof = dict(request_sha256=digest(body), grant=key)
        s = Store(work)
        with closing(s.db):
            lookup = "SELECT * FROM model_calls WHERE id=?"
            with (folder / LOCK).open("r") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                prior = s.sql(lookup, (task_id,)).fetchone()
                if prior:
                    return api._replay(s, prior, proof)
                if s.sql("SELECT 1 FROM model_calls WHERE inputs=?", (digest(encode(proof)),)).fetchone():
                    return api._response("blocked")
                grant = s.read(s.claim(GRANT)["spec"])
                _authorize(s, key, plan, grant)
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
                s.db.create_function("analysis_questions_operation", 0, lambda: task_id)
                model_calls.reserve(s, task_id, s.put(proof), RATE, campaign=campaign)
                reserved = True
                _authorize(s, key, plan, grant)
            try:
                result, cost, breach = study._request(body, secret)
            except (OSError, RuntimeError, ValueError, TypeError):
                result, cost, breach = dict(error="unverified response"), None, True
            if cost is None or breach or type(cost) is not int or not 0 <= cost <= RATE.bound:
                cost, breach = None, True
            model_calls.settle(s, task_id, result, cost, breach)
            return api._replay(s, s.sql(lookup, (task_id,)).fetchone(), proof)
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, TypeError, AttributeError,
            ImportError, sqlite3.Error, model_calls.PeerReservation):
        return api._response("held" if reserved else "blocked")
