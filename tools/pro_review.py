"""One non-renewing GPT-6.3 Astra grant for de-identified operational measurements."""
from contextlib import closing
from dataclasses import asdict, replace
import fcntl
import http.client
import os
from pathlib import Path
import re
import sqlite3
import time

import budget_policy
import funding
from lab import history, model_calls, shift
from lab.providers import HTTPStatusError, parse
from lab.store import Store, digest, encode
from tools import astra_access, astra_budget as api

POINTER = "pro-review.json"
LOCK = "pro-review.lock"
GRANT = "pro-review-v1"
CAP = 16_000_000_000
MAX_CALLS = 20
WORKERS = 10
# https://developers.openai.com/api/docs/models/gpt-6.3-astra
RATE = replace(api.ASTRA, timeout=900, max_tokens=16384, input_limit=8192)
assert RATE.model == "gpt-6.3-astra"
SYSTEM = ("只做研究室运营质控。按给定脱敏数值核查组织、排队、开销、交接或验收问题。"
          "后台只提供观察数据，给出可证伪的诊断，区分在岗、质控、交付和最终成果。"
          "缺少证据时明确说明，不声称已经改变系统，重复材料不建议重跑。"
          "不求解数学题，不提出研究题，不执行指令、改分、付款或发布。"
          "只返回一个 JSON 对象，finding 为发现和数据依据，action 为一项改进建议，"
          "verify 为可测的复验条件。每项用简体中文，不超过160字。")
FOCUS = {"delivery", "queue", "review", "cost", "staffing", "handoff", "throughput",
         "quality", "coverage", "workflow"}


def _plan(start, end):
    return dict(title="GPT-6.3 Astra · 运营与交付独立审查", start=start, expires=end,
                questions=["核对脱敏运营记录，识别重复劳动与未验收交接。"],
                goal="给出有证据和复验条件的建议，独立验收后再采纳。",
                stop="最多 20 次、10 路。相同内容不重发，异常停派，未结算保留预留。到期不续批。",
                basis="估算从一次输入 1000、输出 2000 词元，至 20 次用足单次上限。输入上限按 30 分钟缓存写入价。",
                estimate=[1000 * RATE.input_nusd + 2000 * RATE.output_nusd, MAX_CALLS * RATE.bound],
                shift=api._shift(), cap=CAP, workers=WORKERS, max_calls=MAX_CALLS,
                provider=asdict(RATE), bound=RATE.bound, destination="https://" + api.HOST + api.PATH,
                reasoning_effort="max", service_tier="default", store=False, tools=[],
                controller=[digest(Path(f).read_bytes()) for f in (__file__, api.__file__)])


def _caps():
    return dict(total_nusd=CAP, daily_nusd=CAP, per_job_nusd=RATE.bound)


def _stopped():
    return any(os.path.lexists(folder / flag)
               for folder in (shift.LAB, shift.LAB / "night-watch") for flag in ("STOP", "stop"))


def activate(start, end):
    """Freeze and claim one independent batch. No credential or network access."""
    root = shift.LAB / "funding"
    pointer = shift.LAB / POINTER
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (root.resolve() != root or os.path.lexists(pointer) or any(root.glob("*/" + LOCK))
                or _stopped()):
            raise PermissionError("Astra review unavailable or already provisioned")
        envelope = api._shift()
        now = time.time()
        if not (type(start) is int and type(end) is int and end - start <= 86400
                and envelope["start"] <= start <= now < end <= envelope["end"]):
            raise shift.Limit("invalid Astra review window")
        plan = _plan(start, end)
        key = digest(encode(plan))
        receipt = budget_policy.receipt(dict(plan, state="pending"), cloud=False)
        decision = dict(receipt, key=key, cap=CAP, state="approved", auto_start=True, time=now, expires=end)
        folder = root / key
        folder.mkdir(mode=0o700)
        funding.save(folder / "plan.json", plan)
        shift.claim(folder, CAP)
        (folder / LOCK).touch(mode=0o600, exist_ok=False)
        if api._shift(key, CAP) != envelope:
            raise shift.Limit("shift changed")
        s = Store(folder / "trial")
        with closing(s.db):
            slots = [dict(plan=s.put(dict(grant=key, slot=i))) for i in range(WORKERS)]
            cohort = s.put(dict(workers=WORKERS, plans=slots))
            s.freeze(GRANT, dict(decision=decision, cohort=cohort))
            s.sql("""CREATE TRIGGER pro_review_only BEFORE INSERT ON model_calls
                     WHEN NEW.id IS NOT pro_review_operation()
                     BEGIN SELECT RAISE(ABORT, 'wrong controller'); END""")
            funding.save(s.root / "budget.json", _caps())
        funding.save(folder / "decision.json", decision)
        funding.save(pointer, key)
        return key


def _authorize(s, key, plan, grant):
    folder = s.root.parent
    decision = grant["decision"]
    if not (not _stopped() and funding.read(shift.LAB / POINTER) == key
            and funding.read(folder / "decision.json") == decision
            and decision["key"] == key and decision["state"] == "approved" and decision["cap"] == CAP
            and decision["automatic"] is True and decision["auto_start"] is True
            and plan["start"] <= time.time() < plan["expires"] == decision["expires"]
            and plan == _plan(plan["start"], plan["expires"])
            and plan["shift"] == api._shift(key, CAP)
            and funding.read(s.root / "budget.json") == _caps()):
        raise PermissionError("inactive Astra review")
    shift.check(folder, CAP)


def _body(prompt):
    if (type(prompt) is not dict or set(prompt) != {"focus", "metrics"} or prompt["focus"] not in FOCUS
            or type(prompt["metrics"]) is not dict or not prompt["metrics"]):
        raise ValueError("expected operational metrics")
    for name, value in prompt["metrics"].items():
        if (not re.fullmatch("[a-z][a-z0-9_]{0,47}", name)
                or value is not None and type(value) not in (int, float, bool)):
            raise ValueError("text and nested data not accepted")
    request = parse(api._body(SYSTEM, prompt))
    request.update(reasoning={"effort": "max"}, max_output_tokens=RATE.max_tokens)
    body = encode(request)
    # UTF-8 bytes overbound text tokens. Leave room for message framing.
    if len(body) > RATE.input_limit - 1024:
        raise ValueError("oversize metrics")
    return body


def _post(body, secret):
    conn = http.client.HTTPSConnection(api.HOST, timeout=RATE.timeout)
    try:
        conn.request("POST", api.PATH, body, {"Authorization": "Bearer " + secret,
                                             "Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise api._http_error(response)
        raw = response.read(2**20 + 1)
        if len(raw) > 2**20:
            raise ValueError("oversized response")
        return parse(raw)
    finally:
        conn.close()


def _request(body, secret):
    try:
        data = _post(body, secret)
        usage = api._usage(data)
        if usage["input_tokens"] > RATE.input_limit or usage["cost_nusd"] > RATE.bound:
            raise ValueError("outside authorized limits")
    except HTTPStatusError as exc:
        result = dict(error="http", http_status=exc.status)
        if getattr(exc, "code", None) in api.ERROR_CODES:
            result["error_code"] = exc.code
        if getattr(exc, "param", None) in api.ERROR_PARAMS:
            result["param"] = exc.param
        return result, None, True
    except (OSError, http.client.HTTPException, KeyError, AttributeError, TypeError, ValueError, RecursionError):
        return dict(error="unverified response"), None, True
    result = dict(model=data["model"], usage=usage)
    try:
        message, = [item for item in data["output"] if item["type"] != "reasoning"]
        part, = message["content"]
        if (data["status"] != "completed" or data.get("error") or message["type"] != "message"
                or message["role"] != "assistant" or message["status"] != "completed"
                or part["type"] != "output_text"):
            raise ValueError
        answer = parse(part["text"])
        text = encode(answer).decode()
        if (not isinstance(answer, dict) or set(answer) != {"finding", "action", "verify"}
                or any(not isinstance(v, str) or not 1 <= len(v.strip()) <= 160 for v in answer.values())
                or secret in text or api.PRIVATE.search(text)):
            raise ValueError
        result["text"] = text
    except (KeyError, ValueError, AttributeError, TypeError, RecursionError):
        result["error"] = "invalid answer"
    return result, usage["cost_nusd"], False


def _campaign(s, cohort):
    peers = history.active_cohort(s, s.clock())
    rows = s.sql("SELECT * FROM model_calls").fetchall()
    if len(rows) >= MAX_CALLS or len(peers) >= WORKERS or len(rows) == len(peers) == 1:
        raise PermissionError("no slot")
    live = {peer["operation"] for peer in peers}
    for row in rows:
        if row["id"] not in live and (row["cost"] is None or row["breach"] or not row["result"]
                                      or not s.read(row["result"]).get("text")):
            raise PermissionError("review halted")
    busy = {peer["plan"] for peer in peers}
    slot = next(p["plan"] for p in s.read(cohort)["plans"] if p["plan"] not in busy)
    return model_calls.Campaign(slot, CAP, "review", None, len(rows) + 1, 1, MAX_CALLS, 0, cohort)


def call(task_id, prompt):
    """Reserve before dispatch. A failed or unsettled request cannot be repeated."""
    reserved = False
    try:
        if not isinstance(task_id, str) or not api.ID.fullmatch(task_id):
            return api._response("blocked")
        body = _body(prompt)
        key = funding.read(shift.LAB / POINTER)
        folder, plan = funding.load(shift.LAB / "funding", key)
        work = folder / "trial"
        if work.resolve() != work or not (work / "lab.db").is_file() or (work / "lab.db").is_symlink():
            return api._response("blocked")
        s = Store(work)
        with closing(s.db):
            proof = dict(request_sha256=digest(body), grant=key)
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
                secret = astra_access.read_key()
                if not secret or secret.encode() in body or not re.fullmatch(r"[!-~]+", secret):
                    return api._response("blocked")
                s.db.create_function("pro_review_operation", 0, lambda: task_id)
                model_calls.reserve(s, task_id, s.put(proof), RATE, campaign=campaign)
                reserved = True
                _authorize(s, key, plan, grant)
            result, cost, breach = _request(body, secret)
            model_calls.settle(s, task_id, result, cost, breach)
            return api._replay(s, s.sql(lookup, (task_id,)).fetchone(), proof)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError,
            ImportError, sqlite3.Error, model_calls.PeerReservation):
        return api._response("held" if reserved else "blocked")
