"""Single-question assignments for freed real-analysis proposer seats."""
from contextlib import closing
import fcntl
import sqlite3
import time

import funding
from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import analysis_grant as parent, analysis_questions as q

ERRORS = (OSError, ValueError, KeyError, IndexError, TypeError, sqlite3.Error)


def source():
    return funding.read(shift.LAB / parent.POINTER)


def plan():
    return q.plan()


def origin():
    folder, grant = funding.load(shift.LAB / "funding", source())
    if grant["questions"] != plan() or funding.read(folder/"decision.json")["state"] != "approved":
        raise ValueError("missing source")
    return folder


def row(folder, op):
    root = folder / "trial"
    with closing(sqlite3.connect((root/"lab.db").as_uri()+"?mode=ro", uri=True)) as db:
        return db.execute("""SELECT m.inputs,m.result,m.cost,m.breach,h.at FROM model_calls m
                           JOIN history h ON h.attempt=m.id AND h.outcome='started'
                           WHERE m.id=?""", (op,)).fetchone()


def result(folder, i, stage, *, grant=None):
    if grant is None:
        from tools import analysis_refill_grant as grant
    proof, key, cost, breach, _ = row(folder, grant.operation(i,stage))
    if not key or cost is None or breach or not grant.api.ID.fullmatch(key):
        raise ValueError("missing receipt")
    request = grant._body(i, stage, folder)
    raw = (folder/"trial"/"objects"/key).read_bytes()
    if digest(raw) != key or digest(encode(dict(request_sha256=digest(request),grant=folder.name))) != proof:
        raise ValueError("input or response mismatch")
    r = parse(raw)
    if (r.get("error") or r["model"] != grant.RATE.model or r["usage"]["cost_nusd"] != cost
            or not 0 <= cost <= grant.RATE.bound):
        raise ValueError("failed model call")
    a = parse(r["text"])
    if set(a) != {"claim","proof","limit"} or not all(isinstance(t,str) and t.strip() for t in a.values()):
        raise ValueError("invalid content")
    return a


def single(answer):
    proposals = q.proposals(answer)
    if len(proposals) != 1 or len(answer["claim"].strip().splitlines()) != 1:
        raise ValueError("not one question")
    return proposals[0]


def question(folder, i, *, lookup=None):
    text = single((lookup or result)(folder,i,"propose"))
    if funding.read(folder/"admission"/q.fingerprint(text)) != dict(i=i,grant=folder.name):
        raise ValueError("unadmitted question")
    return text


def body(i,stage,folder,*,lookup=None):
    if type(i) is not int or not 0 <= i < 120:
        raise ValueError("invalid ID")
    scope = plan()[i%30]
    prompt = dict(scope=scope)
    if stage == "propose":
        kinds = ["原条件之外尚待辨清的必要条件", "既有充分条件是否能严格放宽",
                 "退化边界外是否存在相反结论", "两个不同观测条件何时可等价替换"]
        prompt.update(aim=kinds[i//30],task=(
            "独立提出一道有实质新前提、可以证伪的简洁后续题。请自行选题，勿复述主题、改参数、重做采样数或唯一性。"
            "仅提题，勿求解。claim 单行至多180字，写全对象、假设、量词、结论。proof 一句话说明新意，"
            "limit 一句话给出判停条件。没有合适问题时 claim 写无。"))
    elif stage in ("derive","verify"):
        prompt["question"] = question(folder,i,lookup=lookup)
        if stage == "derive":
            prompt["task"] = ("给出可逐行复核的直接证明或明确反例，保留所有假设、量词和边界。未解决时 claim 写未决。合计限1000字。")
        else:
            draft = (lookup or result)(folder,i,"derive")
            prompt["draft"] = {k:q.checked(draft[k]) for k in ("claim","proof","limit")}
            prompt["task"] = ("独立复核原题并尝试推翻结论。claim 首词严格写通过、退回或未决。proof 写独立论证，limit 写边界。不得将模型意见视为形式证明。")
    else:
        raise ValueError("unknown stage")
    return encode(dict(parse(q.payload(prompt)), stream=True))


def allow(folder,i,stage):
    """Eligibility never authorizes replay. The grant separately locks and reserves each ID."""
    from tools import analysis_refill_grant as grant
    try:
        if not 0 <= i < 120:
            return False
        original = origin()
        if stage == "propose":
            if i < 30:
                entry = row(original,parent.operation(i,"propose"))
                if not entry or (entry[2] is None and time.time() < entry[4]+parent.RATE.timeout):
                    return False
            else:
                entry = row(folder,grant.operation(i-30,"propose"))
                if not entry or entry[2] is None or entry[3]:
                    return False
        elif stage == "derive":
            text = single(result(folder,i,"propose"))
            key = q.fingerprint(text)
            if not key or (original/"admission"/key).exists():
                return False
            base = folder/"admission"
            base.mkdir(mode=0o700,exist_ok=True)
            with (base/"lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                if not (base/key).exists():
                    funding.save(base/key,dict(i=i,grant=folder.name))
        body(i,stage,folder)
        return True
    except ERRORS:
        return False
