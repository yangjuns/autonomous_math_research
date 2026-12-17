"""Single frozen batch for new candidates and previously unsent downstream work."""
from contextlib import closing
from dataclasses import asdict
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import time

from tools import analysis_stream_transport as transport
import budget_policy
import funding
from lab import history, model_calls, shift
from lab.providers import parse
from lab.store import Store, digest, encode
from tools import analysis_stream_protocol as protocol
from tools import astra_access, astra_budget as api, growth_study as study

POINTER = "analysis-continuous.json"
LOCK = "analysis-continuous.lock"
GRANT = "analysis-continuous-v1"
CAP = 740_000_000_000
WORKERS = 120
PROPOSERS = 30
START_ID = 240
END_ID = 420
QUESTIONS = END_ID - START_ID
STAGES = ("propose", "derive", "verify", "formalize", "repair")
MAX_CALLS = 1000
MAX_CONSECUTIVE = 3
MAX_TRANSPORT = 10
TRANSPORT_RESULT = digest(encode({"error": "transport"}))
RATE = study.RATE


def _plan(start, end):
    source = protocol.source()
    questions = protocol.plan()
    if (not isinstance(source, str) or not api.ID.fullmatch(source)
            or not isinstance(questions, list) or len(questions) != PROPOSERS
            or not all(isinstance(q, str) and q.strip() and not api.PRIVATE.search(q) for q in questions)
            or len(set(questions)) != PROPOSERS or RATE.model != "gpt-6.3-astra"
            or RATE.bound * MAX_CALLS > CAP):
        raise ValueError("invalid continuous analysis grant")
    return dict(title="GPT-6.3 Astra · 实分析有限观测新题及未发出的后续核验", start=start, expires=end,
                source=source, questions=questions, max_questions=QUESTIONS, proposers=PROPOSERS,
                stages=list(STAGES), first_new_id=START_ID, end_id=END_ID,
                max_consecutive=MAX_CONSECUTIVE, max_transport=MAX_TRANSPORT,
                goal="最多 180 个新提题输入，承接前两批尚未派发的后续阶段。只核验符合前置条件的实分析候选。",
                stop="每阶段每题只派一次。通信失败留足预留，连续 3 次或累计 10 次停派。计费异常、限流、到期立即停派。",
                basis="沿用已核验回执，不重发旧请求。至多 30 路并行提题、120 路总并行。估算按 180 次各输入 500、输出 1000 词元至 1000 次满额。",
                estimate=[QUESTIONS*(500*RATE.input_nusd + 1000*RATE.output_nusd), MAX_CALLS * RATE.bound],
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
            raise PermissionError("Astra continuous analysis grant unavailable or already provisioned")
        envelope = api._shift()
        now = time.time()
        if not (type(start) is int and type(end) is int and end - start <= 86400
                and envelope["start"] <= start <= now < end <= envelope["end"]):
            raise shift.Limit("invalid Astra continuous analysis grant window")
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
            s.sql("""CREATE TRIGGER analysis_stream_only BEFORE INSERT ON model_calls
                     WHEN NEW.id IS NOT analysis_stream_operation()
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
            and s.read(grant["cohort"]) == _cohort(key, lambda x: digest(encode(x)))
            and funding.read(folder / "decision.json") == decision
            and decision["key"] == key and decision["state"] == "approved" and decision["cap"] == CAP
            and decision["exclusive_limit_usd"] == budget_policy.LIMIT_USD
            and decision["authorized_usd"] == CAP / 1e9
            and decision["automatic"] is True and decision["auto_start"] is True
            and plan["start"] <= decision["time"] <= now < plan["expires"] == decision["expires"]
            and plan == _plan(plan["start"], plan["expires"])
            and plan["shift"] == api._shift(key, CAP)
            and funding.read(s.root / "budget.json") == _caps()):
        raise PermissionError("inactive Astra continuous analysis grant")
    shift.check(folder, CAP)


def operation(i, stage):
    if not (type(i) is int and 0 <= i < END_ID and type(stage) is str and stage in STAGES
            and (stage != "propose" or i >= START_ID)):
        raise ValueError("invalid analysis operation")
    return digest(encode([GRANT, i, stage]))


def _body(i, stage, folder):
    body = protocol.body(i, stage, folder)
    if type(body) is not bytes or len(body) > RATE.input_limit - 1024:
        raise ValueError("invalid analysis input")
    request = parse(body)
    if not isinstance(request, dict) or type(request.get("max_output_tokens")) is not int:
        raise ValueError("invalid request envelope")
    for key in ("instructions", "input"):
        text = request.pop(key)
        if not isinstance(text, str) or not text.strip() or api.PRIVATE.search(text):
            raise ValueError("invalid analysis text")
    if request.get("stream") is not True or request != dict(stream=True, model=RATE.model, service_tier="default", store=False, tools=[], tool_choice="none",
                       max_output_tokens=RATE.max_tokens, reasoning={"effort": "max"},
                       text={"format": {"type": "json_object"}}) or request["store"] is not False:
        raise ValueError("invalid analysis request")
    return body


PROPOSALS = frozenset(operation(i, "propose") for i in range(START_ID, END_ID))


def halted(db, now):
    """Read a SQLite snapshot. Only explicit transport failures can remain held off lease."""
    if db.execute("SELECT paused FROM control").fetchone()[0]:
        return True
    total = consecutive = count = 0
    # History sequence, unlike a timestamp, orders simultaneous settlements.
    # Scan the whole grant so late successes never clear a previous stop.
    rows = db.execute("""
        SELECT m.bound,m.cost,m.breach,m.result,m.settled,l.expiry,h.outcome,h.evidence
        FROM model_calls m LEFT JOIN cohort_leases l ON m.id=l.operation
        LEFT JOIN history h ON h.attempt=m.id AND h.outcome!='started' ORDER BY h.seq""")
    for bound, cost, breach, result, settled, expiry, outcome, evidence in rows:
        count += 1
        if count >= MAX_CALLS or breach or bound != RATE.bound:
            return True
        if result is None:
            if cost is not None or settled is not None or not expiry or expiry <= now or outcome:
                return True
            continue
        if settled is None or result != evidence or expiry is not None:
            return True
        if result == TRANSPORT_RESULT and outcome == "transport" and cost is None:
            total += 1
            consecutive += 1
            if total >= MAX_TRANSPORT or consecutive >= MAX_CONSECUTIVE:
                return True
        elif type(cost) is int and 0 <= cost <= bound and outcome in ("success", "invalid answer"):
            consecutive = 0
        else:
            return True
    return False


def _campaign(s, cohort, *, stage):
    if halted(s.db, s.clock()):
        raise PermissionError("continuous grant stopped")
    peers = history.active_cohort(s, s.clock())
    count = s.sql("SELECT count(*) FROM model_calls").fetchone()[0]
    if count >= MAX_CALLS or len(peers) >= WORKERS:
        raise PermissionError("no slot")
    if stage == "propose" and sum(p["operation"] in PROPOSALS for p in peers) >= PROPOSERS:
        raise PermissionError("proposer seats occupied")
    busy = {peer["plan"] for peer in peers}
    slot = next(p["plan"] for p in s.read(cohort)["plans"] if p["plan"] not in busy)
    return model_calls.Campaign(slot, CAP, "independent", None, count+1, 1, MAX_CALLS, 0, cohort)


def _replay(s, row, proof):
    reply = api._replay(s, row, proof)
    if reply["state"] == "held" and not row["breach"] and row["result"] == TRANSPORT_RESULT:
        reply["error"] = "transport"
    return reply


def _request(body, secret, folder, task_id):
    """Keep the exceptional non-breach case narrow. Never trust an unverified cost."""
    try:
        result, cost, breach = transport._request(body, secret, folder, task_id)
        if breach is False and cost is None and result == {"error": "transport"}:
            return result, None, False
        if (breach is False and type(cost) is int and 0 <= cost <= RATE.bound
                and result.get("model") == RATE.model and result["usage"]["cost_nusd"] == cost
                and "http_status" not in result and "error_code" not in result
                and ("error" not in result or result["error"] == "invalid answer")):
            return result, cost, False
        if result.get("error") == "http" and type(result.get("http_status")) is int:
            error = dict(error="http", http_status=result["http_status"])
            for name, allowed in (("error_code", api.ERROR_CODES), ("param", api.ERROR_PARAMS)):
                if result.get(name) in allowed:
                    error[name] = result[name]
            return error, None, True
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    return dict(error="unverified response"), None, True


def call(i, stage):
    """A single-use operation ID, including when the provider drops a connection."""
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
        s = Store(work)
        with closing(s.db), (folder / LOCK).open("r") as lock:
            lookup = "SELECT * FROM model_calls WHERE id=?"
            prior = s.sql(lookup, (task_id,)).fetchone()
            grant = s.read(s.claim(GRANT)["spec"])
            _authorize(s, key, plan, grant)
            if not prior and (halted(s.db, s.clock()) or protocol.allow(folder, i, stage) is not True):
                return api._response("blocked")
            body = _body(i, stage, folder)
            proof = dict(request_sha256=digest(body), grant=key)
            if prior:
                return _replay(s, prior, proof)
            fcntl.flock(lock, fcntl.LOCK_EX)
            prior = s.sql(lookup, (task_id,)).fetchone()
            if prior:
                return _replay(s, prior, proof)
            if s.sql("SELECT 1 FROM model_calls WHERE inputs=?", (digest(encode(proof)),)).fetchone():
                return api._response("blocked")
            _authorize(s, key, plan, grant)
            campaign = _campaign(s, grant["cohort"], stage=stage)
            try:
                secret = astra_access.read_key()
                if not secret or secret.encode() in body or not re.fullmatch(r"[!-~]+", secret):
                    raise ValueError("invalid credentials")
            except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
                s.pause(True)
                return api._response("blocked")
            s.db.create_function("analysis_stream_operation", 0, lambda: task_id)
            model_calls.reserve(s, task_id, s.put(proof), RATE, campaign=campaign)
            reserved = True
            _authorize(s, key, plan, grant)
            fcntl.flock(lock, fcntl.LOCK_UN)
            result, cost, breach = _request(body, secret, folder, task_id)
            # Serialize settlement and admission so failures cannot race the stop check.
            fcntl.flock(lock, fcntl.LOCK_EX)
            model_calls.settle(s, task_id, result, cost, breach)
            return _replay(s, s.sql(lookup, (task_id,)).fetchone(), proof)
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, TypeError, AttributeError,
            ImportError, sqlite3.Error, model_calls.PeerReservation):
        return api._response("held" if reserved else "blocked")
