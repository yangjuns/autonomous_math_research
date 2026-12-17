"""One bounded refill of proposer seats for finite-observation questions."""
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
from tools import analysis_grant as parent, analysis_refill_protocol as protocol
from tools import astra_access, astra_budget as api, growth_study as study

POINTER = "analysis-refill.json"
LOCK = "analysis-refill.lock"
GRANT = "analysis-refill-v1"
CAP = 270_000_000_000
WORKERS = 120
PROPOSERS = 30
QUESTIONS = 120
STAGES = ("propose", "derive", "verify")
MAX_CALLS = QUESTIONS * len(STAGES)
RATE = study.RATE


def _plan(start, end):
    source = protocol.source()
    questions = protocol.plan()
    if (not isinstance(source, str) or not api.ID.fullmatch(source)
            or not isinstance(questions, list) or len(questions) != PROPOSERS
            or not all(isinstance(q, str) and q.strip() and not api.PRIVATE.search(q) for q in questions)
            or len(set(questions)) != PROPOSERS or RATE.model != "gpt-6.3-astra"
            or RATE.bound * MAX_CALLS > CAP):
        raise ValueError("invalid analysis refill grant")
    return dict(title="GPT-6.3 Astra · 实分析有限观测新题补派、推导与复核", start=start, expires=end,
                source=source, questions=questions, max_questions=QUESTIONS, proposers=PROPOSERS, stages=list(STAGES),
                goal="提题席位空出后补派，原批与补派合计至多 30 路提题。最多 120 道互异新题，每题各一次提题、推导和独立复核。",
                stop="每阶段每题仅派一次。重复题或无效答复停止该分支。计费异常、通信失败、限流或到期停止新派。不续批。",
                basis="原批次仅首派 30 路。补派随席位释放启动，同批各阶段合计最多并行 120 路。按 120 次各输入 500、输出 1000 词元至 360 次满额估算。",
                estimate=[QUESTIONS*(500*RATE.input_nusd + 1000*RATE.output_nusd), MAX_CALLS * RATE.bound],
                shift=api._shift(), cap=CAP, workers=WORKERS, max_calls=MAX_CALLS,
                provider=asdict(RATE), bound=RATE.bound, destination="https://" + api.HOST + api.PATH,
                reasoning_effort="max", service_tier="default", store=False, tools=[],
                controller=[digest(Path(f).read_bytes())
                            for f in (__file__, protocol.__file__, study.__file__, api.__file__, transport.__file__, parent.protocol.__file__)])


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
            raise PermissionError("Astra analysis refill grant unavailable or already provisioned")
        envelope = api._shift()
        now = time.time()
        if not (type(start) is int and type(end) is int and end - start <= 86400
                and envelope["start"] <= start <= now < end <= envelope["end"]):
            raise shift.Limit("invalid Astra analysis refill grant window")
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
            s.sql("""CREATE TRIGGER analysis_refill_only BEFORE INSERT ON model_calls
                     WHEN NEW.id IS NOT analysis_refill_operation()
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
        raise PermissionError("inactive Astra analysis refill grant")
    shift.check(folder, CAP)


def operation(i, stage):
    if not (type(i) is int and 0 <= i < QUESTIONS and type(stage) is str and stage in STAGES):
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


PROPOSALS = frozenset(operation(i, "propose") for i in range(QUESTIONS))
ORIGINAL_PROPOSALS = frozenset(parent.operation(i, "propose") for i in range(PROPOSERS))


def _source_slots(folder, key, request_hash, now):
    """The original ledger is read-only. A historical hold is not a live proposer."""
    path = folder / "trial" / "lab.db"
    if path.resolve() != path or not path.is_file():
        raise ValueError("missing source ledger")
    decision = funding.read(folder / "decision.json")
    if decision["key"] != key or decision["state"] != "approved":
        raise PermissionError("unapproved source")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
        db.execute("BEGIN")
        prior = digest(encode(dict(request_sha256=request_hash, grant=key)))
        if db.execute("SELECT 1 FROM model_calls WHERE inputs=?", (prior,)).fetchone():
            raise PermissionError("input already issued in source batch")
        if now >= decision["expires"]:
            return 0
        live = db.execute("""
            SELECT m.id FROM model_calls m JOIN cohort_leases l ON l.operation=m.id
            JOIN history h ON h.attempt=m.id AND h.outcome='started'
            WHERE m.cost IS NULL AND m.result IS NULL AND m.breach=0 AND m.settled IS NULL
              AND l.expiry>? AND h.at<=? AND h.at+?>?""", (now, now, parent.RATE.timeout, now))
        return len(ORIGINAL_PROPOSALS.intersection(row[0] for row in live))


def _campaign(s, cohort, *, stage, source_active):
    peers = history.active_cohort(s, s.clock())
    count = s.sql("SELECT count(*) FROM model_calls").fetchone()[0]
    if count >= MAX_CALLS or len(peers) >= WORKERS:
        raise PermissionError("no slot")
    if stage == "propose" and source_active + sum(p["operation"] in PROPOSALS for p in peers) >= PROPOSERS:
        raise PermissionError("proposer seats occupied")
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
        pointer = shift.LAB / POINTER
        if pointer.is_symlink():
            return api._response("blocked")
        key = funding.read(pointer)
        folder, plan = funding.load(shift.LAB / "funding", key)
        work = folder / "trial"
        source, _ = funding.load(shift.LAB / "funding", plan["source"])
        if (work.resolve() != work or not (work / "lab.db").is_file() or (work / "lab.db").is_symlink()
                or not (folder / LOCK).is_file() or (folder / LOCK).is_symlink()
                or (source / parent.LOCK).is_symlink()):
            return api._response("blocked")
        body = _body(i, stage, folder)
        proof = dict(request_sha256=digest(body), grant=key)
        s = Store(work)
        with closing(s.db):
            lookup = "SELECT * FROM model_calls WHERE id=?"
            with (source / parent.LOCK).open("r") as upstream, (folder / LOCK).open("r") as lock:
                fcntl.flock(upstream, fcntl.LOCK_SH)
                fcntl.flock(lock, fcntl.LOCK_EX)
                prior = s.sql(lookup, (task_id,)).fetchone()
                if prior:
                    return api._replay(s, prior, proof)
                if s.sql("SELECT 1 FROM model_calls WHERE inputs=?", (digest(encode(proof)),)).fetchone():
                    return api._response("blocked")
                grant = s.read(s.claim(GRANT)["spec"])
                _authorize(s, key, plan, grant)
                if not protocol.allow(folder, i, stage):
                    return api._response("blocked")
                original = parse(body)
                original.pop("stream")
                source_active = _source_slots(source, plan["source"], digest(encode(original)), time.time())
                campaign = _campaign(s, grant["cohort"], stage=stage, source_active=source_active)
                if s.sql("SELECT paused FROM control").fetchone()[0]:
                    return api._response("blocked")
                try:
                    secret = astra_access.read_key()
                    if not secret or secret.encode() in body or not re.fullmatch(r"[!-~]+", secret):
                        raise ValueError("invalid credentials")
                except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
                    s.pause(True)
                    return api._response("blocked")
                s.db.create_function("analysis_refill_operation", 0, lambda: task_id)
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
