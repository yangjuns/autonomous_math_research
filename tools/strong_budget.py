"""Single-use shift grant and metered one-shot calls for the cloud research office."""
from contextlib import closing
import fcntl
import http.client
from pathlib import Path
import re
import sqlite3
import time

import budget_policy
import funding
from lab import history, model_calls, shift
from lab.providers import HTTPStatusError, Provider, parse
from lab.store import Store, digest, encode

CAP = 780_000_000_000
WORKERS = 12
MAX_CALLS = 480
BASE = Path(__file__).resolve().parents[1]
SETTINGS = BASE.parent / "research_lab/data/settings.json"
ID = re.compile("[0-9a-f]{64}")
GRANT = "strong-office-v1"


def _provider():
    config = funding.read(BASE / "reviewer.gemini.json")
    config.update(max_tokens=32768, timeout=420)
    provider = Provider(**config)
    if provider != Provider("gemini", "gemini-4-carbon", 32768, 420,
                            input_limit=1048576, output_limit=32768,
                            input_nusd=4000, output_nusd=20000, cached_nusd=200):
        raise PermissionError("unapproved model or tariff")
    return config, provider


def _shift(key=None, cap=None):
    data = shift.active()
    if not data:
        raise shift.Limit("no active shift")
    if key and data["claims"].get("funding/" + key) != cap:
        raise shift.Limit("missing strong office allowance")
    return {k: data[k] for k in ("start", "end", "cap_nusd")}


def _caps(cap):
    return dict(total_nusd=cap, daily_nusd=cap, per_job_nusd=cap)


def activate(start, end, cap_nusd=CAP):
    """Issue one non-renewable grant. The scheduler owns startup and the task queue."""
    root = shift.LAB / "funding"
    pointer = shift.LAB / "strong-office.json"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if root.resolve() != root or pointer.exists() or any(root.glob("*/strong-office.lock")):
            raise PermissionError("strong office already provisioned")
        envelope = _shift()
        config, provider = _provider()
        now = time.time()
        if not (all(type(n) is int for n in (start, end, cap_nusd))
                and envelope["start"] <= start <= now < end <= envelope["end"]
                and end - start <= 86400 and provider.bound <= cap_nusd <= CAP):
            raise shift.Limit("invalid strong office grant")
        plan = dict(
            title="P vs NP · 云端所长、部门督导、课题专家与独立复核",
            questions=["所长 1 人分派最关键的待证命题，部门督导 2 人核查前提和判停条件。",
                       "课题专家 5 人并行论证或找反例，独立复核 4 人核对见证和量词。"],
            goal="每题独立复核，退回缺证推论。未经完整 Lean 核验不发布，不计入最终证明。",
            stop="同一编号只请求一次。达到时间、次数、费用限制或发现计费异常即停。超时保留全额预留。",
            estimate=[min(cap_nusd, n * (i * provider.input_nusd + o * provider.output_nusd))
                      for n, i, o in [(120, 2000, 5000), (360, 8000, 32768)]],
            basis="按 120 至 360 次调用，每次输入 2000 至 8000、含推理输出 5000 至 32768 个词元估算。",
            start=start, expires=end, shift=envelope, cap=cap_nusd, workers=WORKERS,
            max_calls=MAX_CALLS, provider=config, destination=provider.destination,
            reasoning_effort="high", response_format={"type": "json_object"},
            controller=digest(Path(__file__).read_bytes()),
        )
        key = digest(encode(plan))
        receipt = budget_policy.receipt(dict(plan, state="pending"), cloud=False)
        decision = dict(receipt, key=key, state="approved", cap=cap_nusd, time=now,
                        auto_start=True, expires=end)
        folder = root / key
        folder.mkdir(mode=0o700)
        funding.save(folder / "plan.json", plan)
        shift.claim(folder, cap_nusd)
        (folder / "strong-office.lock").touch(mode=0o600, exist_ok=False)
        shift.check(folder, cap_nusd)
        if _shift(key, cap_nusd) != envelope:
            raise shift.Limit("shift changed")
        s = Store(folder / "trial")
        with closing(s.db):
            # model_calls.reserve atomically checks the shared balance and an
            # exclusive slot per concurrent job. A slot may serve later turns.
            slots = [s.put(dict(grant=key, slot=i)) for i in range(WORKERS)]
            cohort = s.put(dict(workers=WORKERS, plans=[dict(plan=k) for k in slots]))
            s.freeze(GRANT, dict(decision=decision, cohort=cohort))
            # Generic lab commands must not reuse this trial's budget.json.
            # Only this controller's reservation connection binds the function.
            s.sql("""CREATE TRIGGER strong_office_only BEFORE INSERT ON model_calls
                     WHEN NEW.id IS NOT strong_operation()
                     BEGIN SELECT RAISE(ABORT, 'wrong research controller'); END""")
            funding.save(s.root / "budget.json", _caps(cap_nusd))
        funding.save(folder / "decision.json", decision)
        funding.save(pointer, key)
        return key


def _authorize(s, key, plan, grant):
    folder = s.root.parent
    decision = grant["decision"]
    if not (funding.read(shift.LAB / "strong-office.json") == key
            and funding.read(folder / "decision.json") == decision
            and decision["key"] == key and decision["state"] == "approved"
            and decision["automatic"] is True and decision["auto_start"] is True
            and decision["cap"] == plan["cap"] <= CAP
            and plan["start"] <= time.time() < plan["expires"] == decision["expires"]
            and plan["shift"] == _shift(key, plan["cap"])
            and plan["controller"] == digest(Path(__file__).read_bytes())
            and funding.read(s.root / "budget.json") == _caps(plan["cap"])):
        raise PermissionError("inactive grant")
    shift.check(folder, plan["cap"])


def _response(state, text="", cost=None):
    return dict(state=state, text=text, usd=None if cost is None else cost / 1e9)


def _replay(s, row, inputs):
    if row["inputs"] != inputs:
        return _response("blocked")
    if row["cost"] is None:
        return _response("held")
    result = s.read(row["result"])
    if row["breach"] or "error" in result:
        return _response("failed", cost=row["cost"])
    return _response("done", result["text"], row["cost"])


def _request(provider, payload, secret):
    # Only retain validated billing fields and a complete JSON answer. Error
    # strings, raw provider responses, headers and keys never enter the ledger.
    try:
        data = provider.post(payload, secret)
    except HTTPStatusError as exc:
        return dict(error="http", http_status=exc.status), None, False
    except (TimeoutError, OSError, http.client.HTTPException):
        return dict(error="transport"), None, False
    except (ValueError, TypeError, AttributeError, RecursionError):
        return dict(error="invalid response"), None, True
    try:
        if data["model"] != provider.model:
            raise ValueError
        usage = provider.usage(data)
    except (KeyError, AttributeError, TypeError, ValueError):
        return dict(error="unverified billing"), None, True
    cost = usage["cost_nusd"]
    result = dict(model=provider.model, usage=usage)
    if (cost > provider.bound or usage["input_tokens"] > provider.input_limit
            or usage["output_tokens"] > provider.output_limit
            or usage["input_tokens"] + usage["output_tokens"] > provider.context_limit):
        return dict(result, error="billing limits"), cost, True
    try:
        choice, = data["choices"]
        message = choice["message"]
        text = message["content"]
        if (choice["finish_reason"] != "stop" or message.get("tool_calls")
                or message.get("function_call") or not isinstance(text, str)
                or secret in text or not isinstance(parse(text), dict)):
            raise ValueError
        result["text"] = text
    except (KeyError, AttributeError, TypeError, ValueError, RecursionError):
        result["error"] = "invalid content"
    return result, cost, False


def call(task_id, system, prompt):
    """Reserve before dispatch. Exact replays read the receipt, never the network."""
    reserved = False
    try:
        if not (isinstance(task_id, str) and ID.fullmatch(task_id)
                and isinstance(system, str) and system.strip()
                and (isinstance(prompt, str) and prompt.strip() or isinstance(prompt, dict) and prompt)):
            return _response("blocked")
        key = funding.read(shift.LAB / "strong-office.json")
        folder, plan = funding.load(shift.LAB / "funding", key)
        work = folder / "trial"
        if work.resolve() != work or not (work / "lab.db").is_file() or (work / "lab.db").is_symlink():
            return _response("blocked")
        config, provider = _provider()
        if config != plan["provider"] or provider.destination != plan["destination"]:
            return _response("blocked")
        payload = provider.request(system, prompt)
        if isinstance(prompt, str):
            payload["messages"][1]["content"] = prompt
        payload["reasoning_effort"] = plan["reasoning_effort"]
        s = Store(work)
        with closing(s.db):
            proof = dict(request_sha256=digest(encode(payload)), grant=key)
            lookup = "SELECT * FROM model_calls WHERE id=?"
            with (folder / "strong-office.lock").open("r") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                row = s.sql(lookup, (task_id,)).fetchone()
                if row:
                    return _replay(s, row, digest(encode(proof)))
                grant = s.read(s.claim(GRANT)["spec"])
                _authorize(s, key, plan, grant)
                count = s.sql("SELECT count(*) FROM model_calls").fetchone()[0]
                cohort = grant["cohort"]
                busy = {r["plan"] for r in history.active_cohort(s, s.clock())}
                slot = next((p["plan"] for p in s.read(cohort)["plans"] if p["plan"] not in busy), None)
                if slot is None or count >= min(MAX_CALLS, plan["max_calls"]):
                    return _response("blocked")
                secret = provider.credential(SETTINGS)
                if secret.encode() in encode(payload):
                    return _response("blocked")
                campaign = model_calls.Campaign(slot, plan["cap"], "research", None,
                                                count + 1, 1, MAX_CALLS, 0, cohort)
                s.db.create_function("strong_operation", 0, lambda: task_id)
                model_calls.reserve(s, task_id, s.put(proof), provider, campaign=campaign)
                reserved = True
                _authorize(s, key, plan, grant)
            result, cost, breach = _request(provider, payload, secret)
            model_calls.settle(s, task_id, result, cost, breach)
            return _replay(s, s.sql(lookup, (task_id,)).fetchone(), digest(encode(proof)))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError,
            sqlite3.Error, model_calls.PeerReservation):
        return _response("held" if reserved else "blocked")
