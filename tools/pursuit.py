"""Order independent hypotheses within a signed study. No transport or ledger writes."""
from collections import deque
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
import re
from threading import Event, Lock
import unicodedata

from lab.store import encode
from tools.astra_budget import PRIVATE


_NAME = re.compile(r"pursuit-x([1-9][0-9]*)-y([1-9][0-9]*)-[a-z0-9]+(?:-[a-z0-9]+)*")
_MAX_CONTEXT = 1800
_PRIVATE = re.compile(
    r"@|://|www\.|localhost|(?:^|[/\\])(?:home|root|users|mnt|tmp|var|etc|srv|opt|workspace)[/\\]|"
    r"[a-z]:[/\\]|~[/\\]|\.\.(?:/|\\)|\.(?:lab|codex|ssh|env)\b|math_research|"
    r"sk-|AIza|gh[pousr]_|github_pat_|AKIA[A-Z0-9]{16}|xox[baprs]-|-----BEGIN|"
    r"password|passwd|secret|bearer|authorization|credential|cookie|private|confidential|"
    r"api[_-]?key|(?:access|refresh|auth|session)[_-]?token|\btoken\b|"
    r"(?:conversation|session|thread|user|agent|request)[_-]?id|"
    r"raw[_-]?(?:message|task|prompt)|chat[_-]?history|messages|system[_-]?prompt|"
    r"(?:assistant|developer|system|user|role)[\"']?[:=]|<\|[a-z_]+\|>|"
    r"密钥|私钥|密码|口令|凭证|令牌|聊天记录|对话原文|会话编号|系统提示|私密|机密|"
    r"\\(?:u[0-9a-f]{4}|x[0-9a-f]{2})|%[0-9a-f]{2}|&#|"
    r"[0-9]{10,}|(?:[0-9]{1,3}\.){3}[0-9]{1,3}|[a-z0-9_-]{32,}", re.I | re.ASCII,
)


def _lane(value):
    return (type(value) is str and bool(value) and value == value.strip()
            and all(not unicodedata.category(c).startswith("C") for c in value))


def config(study):
    """Return (parallel hypotheses, default depth) or None for older studies.

    Each occurrence of a lane in the signed question order is one step.
    The name supplies the default Y. The frozen lanes fix each actual depth.
    """
    if study is None:
        return None
    name = getattr(study, "name", None)
    if type(name) is not str or not name:
        raise ValueError("missing study name")
    if name != "pursuit" and not name.startswith("pursuit-"):
        return None
    match = _NAME.fullmatch(name)
    if not match or len(f"separation-{name}.json") > 255:
        raise ValueError("invalid pursuit name")
    x, y = map(int, match.groups())
    lanes = getattr(study, "lanes", None)
    questions = getattr(study, "questions", None)
    if (x > 100 or type(lanes) not in (tuple, list) or not lanes
            or type(questions) not in (tuple, list) or len(lanes) != len(questions)
            or not all(_lane(lane) for lane in lanes)):
        raise ValueError("invalid pursuit window or lanes")
    return x, y


def _safe(value):
    if type(value) is not str or not 1 <= len(value) <= 6000 or not value.strip():
        return False
    if any(c not in "\r\n\t" and unicodedata.category(c).startswith("C") for c in value):
        return False
    # Scan raw fields before JSON escaping. Fold width and whitespace only
    # for detection, never in the mathematical text passed to the next step.
    folded = "".join(unicodedata.normalize("NFKC", value).split())
    return not (PRIVATE.search(value) or _PRIVATE.search(value) or _PRIVATE.search(folded))


def context(draft, audit):
    """Project a verified pair, or require the independent fallback for this step.

    The controller authenticates both receipts before calling. Reject the whole
    pair on a suspicious field, including one in an omitted proof. Never clip a
    qualification to fit the UTF-8 budget.
    """
    result = {}
    for stage, answer in (("draft", draft), ("audit", audit)):
        if (type(answer) is not dict or set(answer) != {"claim", "proof", "limit"}
                or not all(_safe(value) for value in answer.values())):
            return None
        result[stage] = {key: answer[key].strip() for key in ("claim", "limit")}
    return result if len(encode(result)) <= _MAX_CONTEXT else None


def final_review(study):
    """The frozen context selects the protocol, including on historical replay."""
    return bool(config(study) and getattr(study, "context", "").startswith("整链复审。"))


def decisive(draft):
    """A request for early audit, never an acceptance or a proof credit."""
    return (isinstance(draft, dict) and set(draft) == {"claim", "proof", "limit"}
            and all(_safe(v) for v in draft.values())
            and draft["claim"].startswith(("原命题已证：", "原命题已否：")))


def carry(draft):
    """Use the cumulative solution if safe. Never shorten a mathematical qualification."""
    if (not isinstance(draft, dict) or set(draft) != {"claim", "proof", "limit"}
            or not all(_safe(v) for v in draft.values())):
        return None
    prior = {key: draft[key] for key in ("claim", "limit")}
    return prior if len(encode(prior)) <= _MAX_CONTEXT else None


def run(queues, x, submit, stop_event=None):
    """Run each hypothesis serially, returning 0 on exhaustion and 1 on halt.

    submit(index, stage) owns the ledger and must use only the independent
    alternative when the preceding pair is missing, failed or inadmissible.
    A verified rejection ends this hypothesis, including all later steps.
    A replay therefore uses exactly the same prerequisite as a live step.
    The seat pool may share a threading.Event so a halt wakes its waiters.
    """
    if (type(x) is not int or not 1 <= x <= 100 or not callable(submit)
            or not isinstance(queues, Mapping)
            or (stop_event is not None and not isinstance(stop_event, Event))):
        raise ValueError("invalid pursuit dispatcher")
    stopped = stop_event if stop_event is not None else Event()
    pending, seen = deque(), set()
    for lane, items in queues.items():
        if not _lane(lane) or isinstance(items, (str, bytes)):
            raise ValueError("invalid pursuit lane")
        indices = []
        for index in items:
            if type(index) is not int or index < 0 or index in seen:
                raise ValueError("invalid or duplicate pursuit index")
            seen.add(index)
            indices.append(index)
        if not indices:
            raise ValueError("empty pursuit lane")
        pending.append(sorted(indices))
    if not pending or stopped.is_set():
        return int(stopped.is_set())

    lock = Lock()

    def run_lane(indices):
        for index in indices:
            for stage in ("draft", "audit"):
                if stopped.is_set():
                    return
                state = submit(index, stage)
                if type(state) is str:
                    if stage == "draft" and state == "intermediate":
                        break
                    if ((stage == "audit" and state == "concluded")
                            or (stage == "draft" and state == "draft_limit")):
                        return
                    if state == "done":
                        continue
                    if state == "rejected":
                        return
                    if state == "failed" or (stage == "audit" and state == "inadmissible"):
                        break
                stopped.set()
                return

    def worker(_):
        try:
            while True:
                with lock:
                    if stopped.is_set() or not pending:
                        return
                    indices = pending.popleft()
                run_lane(indices)
        except Exception:
            stopped.set()
        except BaseException:
            stopped.set()
            raise

    slots = min(x, len(pending))
    with ThreadPoolExecutor(max_workers=slots) as pool:
        try:
            list(pool.map(worker, range(slots)))
        except BaseException:
            stopped.set()
            raise
    return int(stopped.is_set())
