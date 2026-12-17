"""Real-analysis queue. Only new proposals and never-issued handoffs qualify."""
from contextlib import closing
import fcntl
from pathlib import Path
import re
import sqlite3

import funding
from lab import shift
from lab.providers import parse
from lab.store import digest,encode
from tools import analysis_grant as original, analysis_refill_grant as refill, analysis_formal_grant as formal
from tools import analysis_questions as q, analysis_refill_protocol as rp, analysis_formal_protocol as fp

compiler_receipt = fp.compiler_receipt
STAGES = ("propose","derive","verify","formalize","repair")
PASS = re.compile(r"^通过(?:[。．.、，,：:！!\s]|$)")
ANGLES = ("只改变一条假设，提出可以区分原结论与更强结论的最小反例问题",
          "寻找另一类观测量给出相同结论所需的精确假设",
          "提出对称情形下的严格改进问题",
          "选择一个尚未覆盖的特殊函数类，考察其最佳常数",
          "比较单侧和双侧条件下的有效范围",
          "提出不同子类之间的极值传递问题")


def plan():
    return q.plan()


def path(g):
    key=funding.read(shift.LAB/g.POINTER)
    if not g.api.ID.fullmatch(key):
        raise ValueError("invalid source")
    return shift.LAB/"funding"/key


def source():
    keys=[]
    for g in (original,refill,formal):
        f=path(g)
        dec=funding.read(f/"decision.json")
        if dec["key"]!=f.name or dec["state"]!="approved" or dec["cap"]!=g.CAP:
            raise ValueError("wrong source")
        keys.append(f.name)
    return digest(encode([fp.source(),keys,digest(Path(fp.__file__).read_bytes())]))


def previous(i,stage):
    if stage in ("formalize","repair"):
        return (formal,i) if i<240 else (None,i)
    if i<120:
        return original, i//4 if stage=="propose" else i
    if i<240:
        return refill,i-120
    return None,i


def result(folder,i,stage):
    from tools import analysis_stream_grant as g
    ancestor,j=previous(i,stage)
    if ancestor and rp.row(path(ancestor), ancestor.operation(j,stage)):
        return (ancestor.protocol.result(path(ancestor),j,stage) if ancestor!=formal else
                rp.result(path(ancestor),j,stage,grant=ancestor))
    return rp.result(folder,i,stage,grant=g)


def question(folder,i):
    if i<120:
        return q.question(path(original),i)
    return rp.single(result(folder,i,"propose"))


def admit(folder,i):
    if i<120:
        question(folder,i)
        return
    key=q.fingerprint(question(folder,i))
    if (path(original)/"admission"/key).exists():
        raise ValueError("duplicate original")
    earlier=path(refill)/"admission"/key
    if earlier.exists() and (i>=240 or funding.read(earlier)!=dict(i=i-120,grant=path(refill).name)):
        raise ValueError("duplicate earlier")
    base=folder/"admission"
    base.mkdir(mode=0o700,exist_ok=True)
    with (base/"lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if not (base/key).exists():
            funding.save(base/key,dict(i=i,grant=folder.name))
        if funding.read(base/key)!=dict(i=i,grant=folder.name):
            raise ValueError("duplicate")


def answer(folder,i,stage):
    record=result(folder,i,stage)
    if record["claim"].strip()!="完整" or not fp.lean.validate(record["proof"]):
        raise ValueError("incomplete source")
    return record["proof"]


def body(i,stage,folder):
    if type(i) is not int or not 0<=i<420 or stage not in STAGES:
        raise ValueError("unknown assignment")
    data=dict(scope=plan()[i//4 if i<120 else i%30])
    if stage=="propose":
        if i<240:
            raise ValueError("no replay")
        data.update(aim=ANGLES[(i-240)//30],task=(
            "提出一道可以独立验证的新问题。只提题，不解题，不做样点个数与唯一性问题，不重复已知题或仅改参数。"
            "题目应短小，优先一步即可检验的条件。claim 单行，至多150字，写清定义、量词、假设和可证伪结论。"
            "proof 一句话说明新意，limit 一句话说明判停证据。没有合适题写无。"))
    else:
        data["question"]=question(folder,i)
        if stage=="derive":
            if i>=120 and funding.read(folder/"admission"/q.fingerprint(data["question"]))!=dict(i=i,grant=folder.name):
                raise ValueError("no admission")
            data["task"]="证明或给出可检验反例。保留假设和边界，论证可逐行检查，不能证明时 claim 写未决。限900字。"
        else:
            draft=result(folder,i,"derive")
            data["draft"]={k:q.checked(draft[k]) for k in ("claim","proof","limit")}
            if stage=="verify":
                data["task"]="独立推导或寻找反例，再核对题设、边界和私稿。claim 仅写通过、退回或未决三者之一。proof 写独立论证，limit 写局限。"
            else:
                review=result(folder,i,"verify")
                if not PASS.match(review["claim"].strip()) or draft["claim"].lstrip().startswith("未决"):
                    raise ValueError("no pass")
                data.pop("draft")
                data["conclusion"]=draft["claim"]
                data["task"]=("请把原问题准确写成完整 Lean 定理并证明。不得缩小量词、改变假设、用占位符、"
                    "公理、元编程或外部程序。成功时 claim 仅写完整，proof 仅写 Lean 4.19.0 源码，limit 中文说明对应。"
                    "无法完成请 claim 写未决，不得声称已证明。"+fp.lean.POLICY)
                if stage=="repair":
                    src=answer(folder,i,"formalize")
                    rec=compiler_receipt(folder,src)
                    if rec["ok"] or rec["reason"]!="compile_error":
                        raise ValueError("no failed build")
                    data.update(source=src,diagnostic=rec["diagnostic"])
                else:
                    data["argument"]=draft["proof"][:650]
    try:
        raw=q.payload(data)
    except ValueError:
        if "argument" not in data:
            raise
        data.pop("argument")
        raw=q.payload(data)
    return encode(dict(parse(raw),stream=True))


def allow(folder,i,stage):
    from tools import analysis_stream_grant as g
    try:
        old,j=previous(i,stage)
        if old and rp.row(path(old),old.operation(j,stage)):
            return False
        if stage=="propose":
            if i<240:
                return False
            if i>=270:
                entry=rp.row(folder,g.operation(i-30,stage))
                if not entry or not entry[1] or entry[3]:
                    return False
        elif stage=="derive":
            admit(folder,i)
        return len(body(i,stage,folder))<=g.RATE.input_limit-1024
    except (ValueError,TypeError,IndexError,KeyError,FileNotFoundError):
        return False


def ledger(folder):
    with closing(sqlite3.connect((folder/"trial"/"lab.db").as_uri()+"?mode=ro",uri=True)) as db:
        return {op:(bool(r) and not breach, r is not None and cost is not None and not breach)
                for op,r,cost,breach in db.execute("SELECT id,result,cost,breach FROM model_calls")}


def candidates(folder):
    from tools import analysis_stream_grant as g
    db={x:ledger(path(x)) for x in (original,refill,formal)}
    db[g]=ledger(folder)
    def at(i,stage):
        old,j=previous(i,stage)
        if old:
            prior=db[old].get(old.operation(j,stage))
            if prior is not None or stage=="propose":
                return prior
        return db[g].get(g.operation(i,stage))
    ready=[]
    for seat in range(30):
        if any(db[refill].get(refill.operation(k,"propose"))==(False,False) for k in range(seat,120,30)):
            # Prior grant is closed to dispatch. Only a still-open socket can occupy a seat.
            if any(e and e[1] is None for e in (rp.row(path(refill),refill.operation(k,"propose")) for k in range(seat,120,30))):
                continue
        for i in range(240+seat,420,30):
            last=at(i,"propose")
            if not last:
                ready.append((i,"propose"))
                break
            if not last[0]:
                break
    # Older handoffs always go first within a stage. An unresolved dependency
    # never consumes a slot or suppresses an independent question.
    for stage,prior in (("formalize","verify"),("verify","derive"),("derive","propose"),("repair","formalize")):
        for i in range(420):
            if i<120 and stage=="derive":
                continue
            if not (at(i,prior) or (False,False))[1] or at(i,stage):
                continue
            if stage=="repair":
                try:
                    receipt=compiler_receipt(folder,answer(folder,i,"formalize"))
                    if receipt["reason"]!="compile_error":
                        continue
                except (ValueError,TypeError,IndexError,KeyError,FileNotFoundError):
                    continue
            ready.append((i,stage))
    return ready
