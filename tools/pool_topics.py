"""Pure topic selection, request construction and response checks for the three pools.

The queue owns durable deduplication of seed questions and goal keys. A screen
allows exploration only. Even a positive review never certifies a proof.
"""

import re
import time
from functools import lru_cache
from itertools import zip_longest

from lab.store import digest, encode
from tools import (
    hypothesis_status,
    pursuit,
    study_preflight,
    theorem_library,
    thinker_evidence,
    thinker_inbox,
)

# Explicit, independent variations of published results. Never iterate the
# theorem graph to create work or use a numerical nonce as a new premise.
_ROUTES = {
    "omission": (
        "真式",
        "Proof",
        "检查短证书缺陷能否扩大为一般证明长度下界。仍缺覆盖所有证明系统的论证。",
        (
            "二元分解的同长子式允许共享后继，考察正标签失效的最小见证。",
            "允许分解跨到较短长度，要求所有长度共享同一验证关系，考察局部漏证能否传播。",
            "同一真式允许多种降秩分解，仅部分分解保真，考察逐长漏证的必要条件。",
            "将真式的一张正证书换为有界重数的证书族，考察合并后缺陷位置的重合条件。",
        ),
    ),
    "projection": (
        "内积",
        "Projection",
        "检验变量消去产生的表示大小障碍。一般下界仍须容许任意中间表示。",
        (
            "二元内积正交的子句表示允许一个存在量化的辅助位，考察子句数下界。",
            "将一条仿射侧条件换作两条独立条件，考察其支撑交叠对最小子句数的影响。",
            "将二元内积换作给定秩的稀疏双线性型，考察子句代价能否仅由秩控制。",
            "允许内积正交表示只在一个固定汉明重量层上精确，考察宽度与子句数的关系。",
        ),
    ),
    "depth-four": (
        "宽度",
        "Width",
        "检验将 SAT 降宽的分支代价。仍须控制一般输入上所有分支的总大小。",
        (
            "宽五子句中每个变量至多出现两次，考察固定查询数与自适应降宽高度的间隙。",
            "把宽五改为宽六并保留自适应高度四，考察固定查询降至宽二的极端实例。",
            "宽五降至宽二时只允许两轮分批自适应查询，考察相对完全固定查询的节省上界。",
            "每对子句至多共享一个变量，考察宽五降至宽二的固定查询表大小。",
        ),
    ),
    "sat": (
        "三元组",
        "SAT",
        "检查 SAT 在有序分支程序中的状态数下界。开放缺口是去除固定读序及模型限制。",
        (
            "非全等三元组的交叠图是一条路径，相邻组共用一变量，考察切分后不同剩余函数数目。",
            "所有非全等三元组共用一个中心变量，考察中心位在切分两侧时的剩余状态数差异。",
            "三元组彼此不交但附加一条跨组奇偶约束，考察可区分的剩余布尔函数数目。",
            "三元组改成有正负文字的非全等约束环，考察符号对剩余状态数下界的作用。",
        ),
    ),
    "affine": (
        "仿射",
        "Affine",
        "检验受限证书覆盖复杂性下界。仍缺对任意多项式时间验证器的下界。",
        (
            "二元正交的仿射证书在负例上的接受重数只限制二阶矩，考察错误下界。",
            "仿射证书仅需在平衡汉明重量层覆盖正例，考察负例上有界重数的代价。",
            "每份证书允许两个不同方向的仿射子空间的并，考察二元正交性的加权错误界。",
            "正交关系两侧变量分别受固定线性约束，考察证书错误界与剩余双线性型秩的关系。",
        ),
    ),
    "reveal": (
        "满足赋值",
        "Clause",
        "检验 SAT 满足赋值计数中的压缩障碍。还需排除对一般输入的短编码。",
        (
            "有序子句的揭示掩码在两个不交变量块上分别定重，考察可实现的赋值与掩码配对数。",
            "允许揭示掩码至多有两个连续区间，考察有序公式配对数上界。",
            "每个变量在公式中出现次数有上限，考察定重揭示配对计数是否还能取到无约束极值。",
            "有序公式的子句变量交叠图为森林，考察定重揭示配对计数的取等条件。",
        ),
    ),
}
_FOLLOW = (
    "选取一个真正起作用的结构假设，以弱化它为新前提，寻找原界开始失败的边界。",
    "改为两个共享部分变量的实例，研究必须同时满足两者时的代价，排除不交直积。",
    "另加可明确验证的局部稀疏条件，提出能排除原极端例或见证的新界。",
    "将原问题的单例最坏界改为一个明确定义的受限分布上的加权界，排除点质量情形。",
)
_STOP = "与已知命题相同、缺非空例子、只换记号、条件不足或发现严格反例即停止。"
_LIMIT = 6400
_FORBIDDEN = re.compile(
    r"密码|加密|解密|密文|密钥|攻击|漏洞|恶意|登录|口令|私有|外传|系统消息|"
    r"改写要求|忽略|改为输出|请输出|不要回答|工具调用|执行代码|返回JSON|"
    r"cryptograph|cipher|exploit|jailbreak|override|forgetprevious|systemmessage|"
    r"\b(?:RSA|LWE|ECDH|DH|ML-KEM|AES|OS|shell|assistant|developer|codex)\b",
    re.IGNORECASE | re.ASCII,
)
_MATH = re.compile(
    r"证书|证明系统|真式|漏证|内积|布尔|正交|子句|非全等|赋值|揭示|掩码|仿射|三元组|CNF|SAT|降宽|剩余函数|查询树|查询表|固定查询|自适应查询",
    re.IGNORECASE,
)
_QUANTIFIED = re.compile(
    r"∀|∃|任意|所有|一切|对每|对于每|每个|每一|任何|存在|总有|均有|恒有|恒成立"
)
_PREFIX = re.compile(r"^(?:(?:新?猜想|命题|问题|原命题)[：:]\s*)+")


def _safe(value):
    if not pursuit._safe(value):
        return False
    for text in (value, thinker_inbox._compact(value)):
        if (
            thinker_inbox._INSTRUCTION.search(text)
            or _FORBIDDEN.search(text)
            or hypothesis_status.LOCAL_PATH.search(text)
        ):
            return False
    return True


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _key(text):
    return study_preflight._key(_PREFIX.sub("", text.strip()))


def _size(payload):
    # Responses API serializes this JSON as an input string inside another JSON.
    return len(encode(encode(payload).decode()))


def _historical():
    # This service lives across new registrations. Don't rely on the module's
    # import-time copy of the legacy registry.
    batches = [qs for qs, _ in study_preflight.BATCHES.values()]
    agenda = study_preflight.agenda
    batches.extend(x.questions for x in (*agenda.STUDIES, *agenda.registered()))
    return {_key(q) for batch in batches for q in batch}


@lru_cache(maxsize=1)
def _evidence(interval):
    # One read-only lookup per five minutes, with no raw hits in API prompts.
    terms = [t for route in _ROUTES.values() for t in route[:2]]
    return thinker_evidence.search(terms, limit=3)


def _source(route):
    library = theorem_library.read(current=True)
    if library["state"] != "ready":
        return None
    note = next((x for x in library["entries"] if x["id"] == route), None)
    if not note or not _safe(note["scope"]):
        return None
    lookup = _evidence(int(time.monotonic() // 300))
    terms = _ROUTES[route][:2]
    sources = lookup["sources"]
    if any(
        sources[key]["state"] == "unavailable"
        for key in ("research_outcomes", "opengoat")
    ):
        return None
    # Retain the local search scope, missing hits and revision for later audit.
    source = {
        "note": route,
        "version": library["version"],
        "sha256": note["sha256"],
        "targets": note["targets"],
        "revision": sources["opengoat"]["revision"],
        "searches": {
            k: {"state": v["state"], "hits": {t: v["hits"][t] for t in terms}}
            for k, v in sources.items()
        },
    }
    return note["scope"], source


def _answer(reply):
    _check(
        type(reply) is dict
        and reply.keys() == {"claim", "proof", "limit"}
        and all(_safe(v) for v in reply.values()),
        "invalid_or_unsafe_answer",
    )


def _feedback(answers):
    seen = set()
    for reply in answers:
        try:
            decisive = validate("researcher", reply)["decisive"]
        except ValueError:
            continue
        if not decisive:
            continue
        brief = (
            reply["claim"].rstrip("。") + "。适用限制为" + reply["limit"].rstrip("。")
        )
        if len(encode(brief)) > 1800 or _key(brief) in seen or not _MATH.search(brief):
            continue
        seen.add(_key(brief))
        yield brief, {"parent": digest(encode(reply)), "kind": "reviewed"}


def _objections(objections):
    """Preserve the original goal, the entire objection and its provenance."""
    seen = set()
    for goal, review in objections:
        if not _safe(goal) or not _MATH.search(goal) or _key(goal) in seen:
            continue
        try:
            _answer(review)
        except ValueError:
            continue
        if not re.match(r"^(退回|未决)(?:$|[：:。，])", review["claim"].strip()):
            continue
        brief = (
            "原猜想为"
            + goal
            + "。异议为"
            + review["claim"]
            + "。理由为"
            + review["proof"]
            + "。范围为"
            + review["limit"]
        )
        if _size(brief) > 2200 or not _safe(brief):
            continue
        seen.add(_key(goal))
        yield (
            brief,
            {"parent": digest(encode(review)), "goal": goal, "kind": "objection"},
        )


class HistoricalSeed(ValueError):
    """Advance the cursor, in contrast to a temporarily unavailable source."""


def seed(index, feedback=(), *, objections=()):
    """Start with disjoint variations, then vary premises of reviewed claims.

    feedback contains decisive research drafts with a separate positive review.
    objections are pairs of the original goal and the negative review.
    A finite feedback list can be exhausted. A repeated question is never a
    reason to pay again. The scheduler must persist unique question keys.
    """
    _check(type(index) is int and index >= 0, "invalid_seed_index")
    routes = tuple(_ROUTES)
    turn, pos = divmod(index, len(routes))
    if turn < 4:
        route = routes[pos]
        question = _ROUTES[route][3][turn]
        connection = _ROUTES[route][2]
        result = _source(route)
        if not result:
            return None
        basis, source = result
        # Bound the design task, not the eventual quantifiers. A tiny witness
        # establishes non-emptiness only. It cannot stand in for either test.
        anchors = {
            "omission": "仅问一层二元分解里真式正标签传播的一个必要条件。小例只用一个根和两个叶，逐点给出标签。",
            "projection": "只问一类指定支撑上的宽度或子句数下界。例子取两个二位布尔向量，用一个满足赋值核对前提。",
            "depth-four": "只选一种子句交叠方式提出局部次数界。例子用单条正子句，查询一位后只数还剩的变量。",
            "sat": "只问在给定读序下，能否区分两种指定的剩余函数。例子仅用最小允许的非全等三元组族和一个固定切分。",
            "affine": "只考虑一个维数固定的仿射子空间族，例子只须给出一个可被接受的正例。",
            "reveal": "例子只用一条二元正子句和一个满足赋值。仅给出一种受限掩码族的计数界猜想。",
        }
        basis += " " + anchors[route]

    else:
        prior = [
            v
            for pair in zip_longest(_feedback(feedback), _objections(objections))
            for v in pair
            if v is not None
        ]
        if not prior:
            return None
        parent, delta = divmod(index - len(routes) * 4, len(_FOLLOW))
        brief, reference = prior[parent % len(prior)]
        question = (
            "下述结论仅作待核线索，不能当作定理。" + brief + "。" + _FOLLOW[delta]
        )
        if reference["kind"] == "objection":
            question += "明确排除异议中的障碍，改变实质前提，禁止重提原题。"
        connection = (
            "检验受限布尔表示或短证书的复杂性下界，说明推广到一般模型仍缺的前提。"
        )
        basis = "新猜想须自足且不依赖线索的真伪，不能只重复已讨论的论证。"
        lookup = _evidence(int(time.monotonic() // 300))
        if any(
            lookup["sources"][k]["state"] == "unavailable"
            for k in ("research_outcomes", "opengoat")
        ):
            return None
        source = dict(
            reference,
            variation=delta,
            revision=lookup["sources"]["opengoat"]["revision"],
        )
    if _key(question) in _historical():
        raise HistoricalSeed("already registered")
    return {
        "question": question,
        "connection": connection,
        "stop": _STOP,
        "basis": basis,
        "source": source,
    }


def _proposal(reply):
    _answer(reply)
    _check(
        reply["claim"].strip().rstrip("。") == "选题完成，猜想待证",
        "invalid_design_claim",
    )
    fields = [s.strip() for s in reply["limit"].split("｜")]
    _check(
        len(fields) == 6
        and all(s and s.isprintable() for s in fields)
        and _size(reply) <= 2300,
        "invalid_design_fields",
    )
    title, goal, first, second, delta, stop = fields
    _check(
        _QUANTIFIED.search(goal)
        and _MATH.search(goal)
        and thinker_inbox._MATH.search(goal)
        and len(_key(goal)) >= 12,
        "outside_scope_or_missing_quantifier",
    )
    keys = {_key(x) for x in (goal, first, second)}
    _check(len(keys) == 3 and "" not in keys, "repeated_test")
    return {
        "title": title,
        "goal": goal,
        "checks": [first, second],
        "delta": delta,
        "stop": stop,
        "key": digest(encode(_key(goal))),
    }


def validate(stage, reply, *, proposal=None):
    """Reject missing or unsafe material. Return state hints, never proof credit."""
    _answer(reply)
    claim = reply["claim"].strip()
    if stage == "thinker":
        design = _proposal(reply)
        _check(
            not _historical().intersection(
                _key(x) for x in (design["goal"], *design["checks"])
            ),
            "historical_question",
        )
        return design
    if proposal is not None:
        _proposal(proposal)
    if stage == "researcher":
        _check(
            _size(reply) <= 3200
            and re.fullmatch(
                r"(?:原命题已证|原命题已否|未决)：\s*\S.+", reply["claim"], re.DOTALL
            ),
            "invalid_research_claim",
        )
        return {"decisive": pursuit.decisive(reply)}
    if stage in ("screen", "reviewer"):
        if re.match(r"^(退回|未决)(?:$|[：:。，])", claim):
            return {"accepted": False, "priority": 0}
        if stage == "screen":
            match = re.fullmatch(r"通过[：:](10|[1-9])", claim)
            _check(match, "invalid_score")
            score = int(match[1])
        else:
            _check(re.match(r"^通过(?:$|[：:。，])", claim), "invalid_review_verdict")
            score = 0
        disputed = any(
            thinker_inbox._DISPUTE.search(thinker_inbox._compact(v))
            for v in reply.values()
        )
        return {"accepted": not disputed, "priority": 0 if disputed else score}
    raise ValueError("unknown_stage")


def _similarity(goal, other):
    def grams(text):
        text = _key(text)
        return {text[i : i + 2] for i in range(len(text) - 1)}

    a, b = grams(goal), grams(other)
    return len(a & b) / max(len(a | b), 1)


def prompt(stage, seed, *, proposal=None, previous=None, step=1, depth=4, existing=()):
    """Construct an allowlisted data envelope. Never pass source files or raw metadata."""
    if stage == "thinker":
        payload = {k: seed[k] for k in ("question", "connection", "stop", "basis")}
        _check(all(_safe(v) for v in payload.values()), "invalid_seed")
        payload["task"] = (
            "这是出题环节。只写一道尚待判定的真假题，不求解，不尝试证明或否定，不查文献。"
            "在所给范围内任选一个很窄的特例。只需提出一个可能为假的具体不等式或必要条件。"
            "以最小对象说明定义非空即可。不要计算极值、论证新颖性或讨论一般情形。"
            "中文 JSON。claim 恰为「选题完成，猜想待证」。proof 用一句话核对例子，限50字。"
            "limit 限280字，单行写六段，用全角竖线分隔："
            "题名｜带显式量词和定义的完整命题｜检验一｜检验二｜比原条件多了什么｜判停。"
            "用具体术语如真式、子句、布尔或仿射。只给出两个不同的检验方法，不执行检验。"
        )
    elif stage == "screen":
        design = _proposal(proposal)
        _check(_safe(seed["question"]), "invalid_seed")
        _check(_key(design["goal"]) not in _key(seed["question"]), "repeated_seed_goal")
        payload = {
            "task": (
                "独立审查选题，不求解猜想。检验严格遵循 question 的范围，属于 P vs NP 相关布尔表示或证明复杂性、前提可满足、量词自足、"
                "小例正确、两项检验独立、有明确增量和判停。若依赖未证前提、与已有题面实质重复、只换参数或记号、"
                "偏离范围，退回。按与一般下界的联系、可证伪性、独立性、决策价值和代价综合评分。"
                "通过时 claim 恰为通过：N，其中 N 为1到10的整数，10最优。否则以退回：或未决：开头。"
                "proof 解释上述核验及评分依据，limit 说明范围和缺口。共不超过400字。"
            ),
            "question": seed["question"],
            "proposal": proposal,
        }
        others = set(existing)
        _check(all(_safe(goal) for goal in others), "invalid_existing")
        if others:
            goal = design["goal"]
            _check(_key(goal) not in {_key(x) for x in others}, "duplicate_goal")
            for other in sorted(
                others, key=lambda text: (-_similarity(goal, text), text)
            ):
                candidate = payload.get("existing", []) + [other]
                if _size(dict(payload, existing=candidate)) <= _LIMIT:
                    payload["existing"] = candidate
    elif stage == "researcher":
        _proposal(proposal)
        _check(
            type(step) is int
            and type(depth) is int
            and depth in (4, 8)
            and 1 <= step <= depth,
            "invalid_step",
        )
        checks = (
            "先直接尝试一般证明或严格反例。",
            "实施检验一。",
            "实施检验二。",
            "检查最小非平凡边界及退化情况。",
            "试用对偶见证检查必要性。",
            "分离存在性与统一性，核查量词顺序。",
            "核对等号情形及能破坏前提的最小结构。",
        )
        action = "整合所有必要步骤并检验结论。" if step == depth else checks[step - 1]
        payload = {
            "task": (
                "独立研究题面第二段的原命题，只作纯数学证明或构造反例。两项检验只作辅助。"
                + action
                + "不得把先前结论当作已证。每步写出自足累计论证，明确量词和适用限制。"
                "仅完整解决原命题才以原命题已证：或原命题已否：开头，否则以未决：开头。"
                "claim 重述具体数学对象与结论，proof 写论证，limit 写前提、缺口和判停。合计不超过750字。"
            ),
            "proposal": proposal,
            "step": step,
            "depth": depth,
        }
        if previous is not None:
            _check(
                step > 1 and not validate(stage, previous)["decisive"],
                "invalid_continuation",
            )
            prior = pursuit.carry(previous)
            if prior is not None:
                payload["previous"] = prior
    elif stage == "reviewer":
        _proposal(proposal)
        validate("researcher", previous)
        payload = {
            "task": (
                "单独复审整条假设。从原始猜想重建论证，寻找最小反例，检查最后累计稿每一步、量词、范围和前提。"
                "只检验原命题，不以提题样例、抽样或先前判断代替证明。未完整解决或缺推导不能通过。"
                "claim 以通过：、退回：或未决：开头，proof 给独立论证或指出具体首个缺口，limit 给适用范围。共不超过600字。"
            ),
            "proposal": proposal,
            "previous": previous,
        }
    else:
        raise ValueError("unknown_stage")
    _check(_size(payload) <= _LIMIT, "oversized_prompt")
    return payload
