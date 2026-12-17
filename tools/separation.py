"""One bounded batch for the current proof gap. Explicit activation, automatic handoff."""
from contextlib import closing
from dataclasses import asdict
import fcntl
import os
from pathlib import Path
import sqlite3
import time

import budget_policy
import funding
from lab import history, mission, model_calls, shift
from lab.providers import integer, parse
from lab.store import Store, digest, encode
from tools import pursuit, study_queue, astra_access, astra_budget as api, growth_study as study, separation_agenda as agenda
from tools import analysis_stream_transport as transport, separation_protocol as protocol

GRANT = "separation-v1"
ISOLATION = "terminal-invalid-prompt-lane-v1"
POINTER = agenda.CURRENT.pointer
LOCK = Path(POINTER).with_suffix(".lock").name
RATE = study.RATE
TOPICS = agenda.CURRENT.questions
WORKERS = protocol.workers_for(TOPICS)
FINAL = pursuit.final_review(agenda.CURRENT)
MAX_CALLS = len(TOPICS) + (len(set(agenda.CURRENT.lanes)) if FINAL else len(TOPICS))
CAP = agenda.CURRENT.cap
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, IndexError,
          sqlite3.Error, model_calls.PeerReservation)


def plan(start, end):
    record = funding.read(mission.PROOF)
    focus = mission.focus(0, record)
    if (focus["plans"] and not focus["remaining"] or RATE.bound * MAX_CALLS > CAP
            or not TOPICS or len(set(TOPICS)) != len(TOPICS) or RATE.model != "gpt-6.3-astra"):
        raise ValueError("invalid or completed research scope")
    for question in TOPICS:
        if "JSON" not in parse(protocol.body(question, None))["input"]:
            raise ValueError("JSON response mode requires explicit input instruction")
    files = (__file__, agenda.__file__, protocol.__file__, transport.__file__, study.__file__, api.__file__)
    extra = {}
    if agenda.CURRENT.lanes:
        files += (study_queue.__file__,)
        extra = dict(lanes=list(agenda.CURRENT.lanes), manifest=agenda.CURRENT.manifest)
    window = pursuit.config(agenda.CURRENT)
    if window:
        from tools import study_receipts, separation_status, hypothesis_pool
        files += (pursuit.__file__, study_receipts.__file__, separation_status.__file__, hypothesis_pool.__file__)
        extra.update(parallel=window[0], depth=window[1], rejection_policy=ISOLATION)
        if FINAL:
            extra.update(review_mode="final", draft_failure_limit=2)
    return dict(**extra, title="P vs NP · " + agenda.CURRENT.title,
                questions=list(TOPICS), proof_scope=dict(protocol.scope_for(agenda.CURRENT), reviewed_at=focus["reviewed_at"]),
                goal=agenda.CURRENT.title,
                stop=(("按假设四问或八问封顶，决定性结果提前送审，整条只独立复审一次。同一假设连续两次已结算的无效初稿则停止余问并释放席位。" if FINAL else "每题一稿一审。")
                      + "仅发送前建连瞬断可重连一次。确认 invalid_prompt 后保留全额预留，"
                      "隔离该假设及后续，原席改派已签候补。截断仅停止该题。其他未知费用、限流、"
                      "到期或预算变化停止新增调用，不续批。" if window else
                      "每题一稿一审，各题并行，截断仅停止该题。未结算异常、限流、到期或预算变化停止新增调用，不续批。"),
                basis=agenda.CURRENT.basis + f"按{MAX_CALLS}次各输入1000、输出6000词元估计，最高按预留上界。"
                      + ("仅发送公开数学问题、同假设前步的脱敏结论与限制，以及本题脱敏稿。" if window
                         else "仅发送公开数学问题及本题脱敏稿。"),
                estimate=[MAX_CALLS*(1000*RATE.input_nusd + 6000*RATE.output_nusd), MAX_CALLS*RATE.bound],
                start=start, expires=end, workers=protocol.workers_for(TOPICS), max_calls=MAX_CALLS, shift=api._shift(),
                cap=CAP, bound=RATE.bound, provider=asdict(RATE), reasoning_effort="max", service_tier="default",
                store=False, tools=[], destination="https://"+api.HOST+api.PATH,
                controller=[digest(Path(f).read_bytes()) for f in files])


def caps():
    return dict(per_job_nusd=RATE.bound, daily_nusd=CAP, total_nusd=CAP)


def cohort(key, put, workers):
    integer(workers, 1, protocol.MAX_WORKERS)
    return dict(workers=workers, purpose=model_calls.INDEPENDENT_BATCH,
                plans=[dict(plan=put(dict(grant=key, slot=i))) for i in range(workers)])


def _check_prior(root):
    """The earlier controller stopped at its first question. Its reservation is final here."""
    from tools import separation_status
    prior_topics = set(protocol.TOPICS + protocol.INDEPENDENT + protocol.CERTIFICATES)
    if len({item.pointer for item in agenda.STUDIES}) != len(agenda.STUDIES):
        raise PermissionError("duplicate study")
    for item in agenda.STUDIES:
        if prior_topics.intersection(item.questions) or len(set(item.questions)) != len(item.questions):
            raise PermissionError("repeated historical assignment")
        prior_topics.update(item.questions)
    for name in separation_status.INDEPENDENT_POINTERS:
        if name == POINTER:
            continue
        prior = shift.LAB / name
        if prior.exists():
            from tools.study_close import checked_prior
            checked_prior(prior, time.time())
        elif any(root.glob("*/" + prior.with_suffix(".lock").name)):
            raise PermissionError("missing preceding independent grant")
    for offset, name in enumerate(("separation", "separation-next")):
        old = shift.LAB / (name + ".json")
        if not old.exists():
            if any(root.glob("*/"+name+".lock")):
                raise PermissionError("missing previous grant")
            continue
        folder, prior = funding.load(root, funding.read(old))
        db_path = folder/"trial/lab.db"
        if prior["questions"] != list(protocol.TOPICS[offset:]) or db_path.resolve() != db_path:
            raise PermissionError("unexpected prior grant")
        with closing(sqlite3.connect(db_path.as_uri()+"?mode=ro", uri=True)) as db:
            rows = db.execute("SELECT id,inputs,result FROM model_calls").fetchall()
        first = protocol.TOPICS[offset]
        if (len(rows) != 1 or not rows[0][2] or rows[0][0] != digest(encode([GRANT, first, "draft"]))
                or rows[0][1] != digest(encode(_proof(folder.name,protocol.body(first,None))))
                or first in TOPICS):
            raise PermissionError("prior assignment overlaps new questions")


def activate():
    """Caller deliberately authorizes one new set of questions. Never called by a timer."""
    root = shift.LAB / "funding"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    pointer = shift.LAB / POINTER
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (root.resolve() != root or os.path.lexists(pointer) or any(root.glob("*/"+LOCK))
                or study._stopped()):
            raise PermissionError("already provisioned or stopped")
        _check_prior(root)
        now = time.time()
        end = min(api._shift()["end"], int(now) + 4*3600)
        if now + RATE.timeout >= end:
            raise shift.Limit("not enough time for a first call")
        p = plan(int(now), end)
        key = digest(encode(p))
        approval = budget_policy.receipt(dict(p, state="pending"), cloud=False)
        receipt = dict(approval, state="approved", auto_start=True, key=key, cap=CAP, expires=end, time=now)
        folder = root / key
        folder.mkdir(mode=0o700)
        funding.save(folder/"plan.json", p)
        (folder/LOCK).touch(mode=0o600, exist_ok=False)
        shift.claim(folder, CAP)
        if api._shift(key, CAP) != p["shift"]:
            raise shift.Limit("shift changed")
        s = Store(folder/"trial")
        with closing(s.db):
            s.freeze(GRANT, dict(decision=receipt, cohort=s.put(cohort(key, s.put, p["workers"]))))
            s.sql("""CREATE TRIGGER separation_only BEFORE INSERT ON model_calls
                     WHEN NEW.id IS NOT separation_operation()
                     BEGIN SELECT RAISE(ABORT, 'wrong controller'); END""")
            funding.save(s.root/"budget.json", caps())
        funding.save(folder/"decision.json", receipt)
        funding.save(pointer, key)
        return key


def authorize(s, key, p):
    folder = s.root.parent
    if os.path.lexists(shift.LAB / "funding" / "retired-studies" / key):
        raise PermissionError("permanently closed grant")
    grant = s.read(s.claim(GRANT)["spec"])
    d = grant["decision"]
    now = time.time()
    if not (not study._stopped() and funding.read(shift.LAB/POINTER) == key
            and funding.read(folder/"decision.json") == d and d["key"] == key
            and d["state"] == "approved" and d["cap"] == CAP and d["automatic"] is True
            and d["auto_start"] is True and d["authorized_usd"] == CAP/1e9
            and d["exclusive_limit_usd"] == budget_policy.LIMIT_USD
            and p["start"] <= d["time"] <= now < now + RATE.timeout < p["expires"] == d["expires"]
            and funding.read(folder/"plan.json") == p == plan(p["start"], p["expires"])
            and p["shift"] == api._shift(key, CAP)
            and s.read(grant["cohort"]) == cohort(key, lambda obj: digest(encode(obj)), p["workers"])
            and funding.read(s.root/"budget.json") == caps()
            and not s.sql("SELECT paused FROM control").fetchone()[0]):
        raise PermissionError("grant inactive")
    shift.check(folder, CAP)
    return grant["cohort"]


def operation(i, stage):
    if type(i) is not int or not 0 <= i < len(TOPICS) or stage not in ("draft", "audit"):
        raise ValueError("unknown operation")
    return digest(encode([GRANT, TOPICS[i], stage]))


def _proof(key, body):
    return dict(grant=key, request_sha256=digest(body))


def _previous(i):
    """Inside the batch lock, require the previous step to have settled."""
    if not pursuit.config(agenda.CURRENT):
        return None
    lanes = agenda.CURRENT.lanes
    prev = next((j for j in range(i-1, -1, -1) if lanes[j] == lanes[i]), None)
    if prev is None:
        return None
    from tools.study_receipts import load_study
    report, rows = load_study(POINTER)
    if report["state"] not in ("ready", "active", "done") or len(rows) != len(TOPICS):
        raise PermissionError("predecessor not verified")
    if i + 1 in report.get("skipped_indices", ()):
        raise PermissionError("question is outside the remaining signed lane")
    parent = rows[prev]
    states = parent["draft_state"], parent["audit_state"]
    if pursuit.final_review(agenda.CURRENT):
        if states == ("failed", "unsent"):
            return None
        if states != ("success", "deferred") or pursuit.decisive(parent["draft"]):
            raise PermissionError("lane already ended or has no authenticated predecessor")
        return pursuit.carry(parent["draft"])
    if states not in (("success","success"), ("failed","unsent"),
                      ("success","failed"), ("success","inadmissible")):
        raise PermissionError("previous attempt unfinished")
    return pursuit.context(parent["draft"], parent["audit"])


def _draft(s, key, i, previous=None):
    row = s.sql("SELECT * FROM model_calls WHERE id=?", (operation(i, "draft"),)).fetchone()
    if not row:
        raise PermissionError("missing draft")
    prior = api._replay(s, row, _proof(key, protocol.body(TOPICS[i], None, previous=previous)))
    if prior["state"] != "done":
        raise PermissionError("invalid draft")
    result = s.read(row["result"])
    if result["model"] != RATE.model or result["usage"]["cost_nusd"] != row["cost"]:
        raise PermissionError("invalid draft billing")
    return parse(prior["text"])


def _slot(s, group):
    peers = history.active_cohort(s, s.clock())
    frozen = s.read(group)
    if len(peers) >= frozen["workers"]:
        raise PermissionError("no slot")
    busy = {r["plan"] for r in peers}
    count = s.sql("SELECT count(*) FROM model_calls").fetchone()[0]
    if count >= MAX_CALLS or s.sql("""SELECT 1 FROM model_calls m
        LEFT JOIN cohort_leases l ON m.id=l.operation
        WHERE m.breach OR (m.cost IS NULL AND m.result IS NULL AND
          (l.expiry IS NULL OR l.expiry <= ?)) LIMIT 1""", (s.clock(),)).fetchone():
        raise PermissionError("batch halted")
    pending = s.sql("SELECT count(*) FROM model_calls WHERE cost IS NULL AND result IS NOT NULL").fetchone()[0]
    if pending:
        # The grant lock is held. Re-read the full signed input chain, terminal
        # evidence and every unpriced result before issuing a different request.
        from tools import separation_status as status
        report = status._report(shift.LAB / POINTER, s.root.parent.name, s.clock())
        if report['rejected'] != pending or report['state'] not in ('ready', 'active'):
            raise PermissionError("unverified reservation")
    free = next(r["plan"] for r in frozen["plans"] if r["plan"] not in busy)
    return model_calls.Campaign(free, CAP, "independent", None, count + 1, 1, MAX_CALLS, 0, group)


def call(i, stage):
    reserved = False
    try:
        op = operation(i, stage)
        pointer = shift.LAB / POINTER
        key = funding.read(pointer)
        if pursuit.config(agenda.CURRENT):
            from tools.hypothesis_pool import owns
            if not owns(key, agenda.CURRENT.lanes[i]):
                raise PermissionError('hypothesis needs a live pool lease')
        folder, p = funding.load(shift.LAB/"funding", key)
        work = folder/"trial"
        if (pointer.is_symlink() or work.resolve() != work or (folder/LOCK).is_symlink()
                or (work/"lab.db").is_symlink() or not (work/"lab.db").is_file()):
            return api._response("blocked")
        s = Store(work)
        with closing(s.db), (folder/LOCK).open("r") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            previous = _previous(i)
            draft = _draft(s, key, i, previous) if stage == "audit" else None
            if (stage == "audit" and pursuit.final_review(agenda.CURRENT)
                    and agenda.CURRENT.lanes[i] in agenda.CURRENT.lanes[i+1:]
                    and not pursuit.decisive(draft)):
                raise PermissionError("intermediate review is outside the grant")
            try:
                body = protocol.body(TOPICS[i], draft, previous=previous)
            except ValueError:
                if stage == "audit":
                    return api._response("inadmissible")
                raise
            proof = _proof(key, body)
            lookup = "SELECT * FROM model_calls WHERE id=?"
            prior = s.sql(lookup, (op,)).fetchone()
            if prior:
                return api._replay(s, prior, proof)
            if s.sql("SELECT 1 FROM model_calls WHERE inputs=?", (digest(encode(proof)),)).fetchone():
                return api._response("blocked")
            group = authorize(s, key, p)
            campaign = _slot(s, group)
            secret = astra_access.read_key()
            if not secret or secret.encode() in body:
                raise PermissionError("credential check failed")
            s.db.create_function("separation_operation", 0, lambda: op)
            model_calls.reserve(s, op, s.put(proof), RATE, campaign=campaign)
            reserved = True
            authorize(s, key, p)
            fcntl.flock(lock, fcntl.LOCK_UN)
            try:
                isolate = p.get('rejection_policy') == ISOLATION
                opts = dict(retry_connect=True) if isolate else {}
                result, cost, breach = transport._request(body, secret, folder, op, **opts)
                if isolate and cost is None and breach is True and result == dict(
                        error="unverified response", error_code="invalid_prompt"):
                    from tools import separation_status as status
                    # Preserve the raw refusal, bind the actual terminal stream
                    # to its receipt and keep the full charge reserved (NULL).
                    trace = status._refusal_digest(folder, op)
                    result = dict(result, refusal_trace=trace)
                    breach = False
                elif (breach is not False or type(cost) is not int or not 0 <= cost <= RATE.bound
                        or result["model"] != RATE.model or result["usage"]["cost_nusd"] != cost):
                    cost, breach = None, True
            except ERRORS:
                result, cost, breach = dict(error="unverified response"), None, True
            fcntl.flock(lock, fcntl.LOCK_EX)
            model_calls.settle(s, op, result, cost, breach)
            if cost is None and not breach and 'refusal_trace' in result:
                rows, paused, _, _ = status._ledger(work, funding.read(folder/"decision.json"))
                if not paused and status._rejected(work, op, rows[op]):
                    return api._response('rejected')
            return api._replay(s, s.sql(lookup, (op,)).fetchone(), proof)
    except ERRORS:
        return api._response("held" if reserved else "blocked")


def run():
    """Continue only never-reserved operations. Replayed rows incur no provider call."""
    lanes = agenda.CURRENT.lanes or ("single",) * len(TOPICS)
    if len(lanes) != len(TOPICS):
        raise ValueError("wrong direction count")
    queues = {}
    for i, lane in enumerate(lanes):
        queues.setdefault(lane, []).append(i)

    def submit(i, stage):
        result = call(i, stage)
        print(i+1, stage, result["state"], result["usd"], flush=True)
        return result["state"]

    if pursuit.config(agenda.CURRENT):
        raise PermissionError('use tools.hypothesis_handoff with an approved new grant')
    return study_queue.run(queues, WORKERS, submit)


if __name__ == "__main__":
    raise SystemExit(run())
