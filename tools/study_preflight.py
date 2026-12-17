"""Read-only candidate check. Run python3 -B -m tools.study_preflight path.json.

The digest covers both the Study and its per-question gates. A passing result
does not establish mathematical independence, authorize spending or replace
any of the live controller's checks.
"""
import argparse
from contextlib import ExitStack
from dataclasses import replace
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

import budget_policy
from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import separation_agenda as agenda, separation_protocol as protocol
from tools.separation_status import BATCHES

MAX_FILE_BYTES = 8 * 1024 * 1024
STUDY_FIELDS = {"name", "title", "context", "questions", "basis", "cap"}
GATE_FIELDS = {"evidence", "decision", "stop"}


class InvalidCandidate(ValueError):
    """Messages must contain only public error codes and row numbers."""


def _require(condition, code):
    if not condition:
        raise InvalidCandidate(code)


def _text(value, code):
    _require(type(value) is str and value.strip() and not protocol.api.PRIVATE.search(value)
             and all(c in "\t\r\n" or unicodedata.category(c) not in ("Cc", "Cf", "Cs") for c in value),
             code)


def _key(question):
    # Keep exponents, inequalities, case and decimal points significant.
    text = "".join(unicodedata.normalize("NFC", question).split())
    text = text.translate(str.maketrans("，．（）［］｛｝", ",.()[]{}"))
    return re.sub(r"[。！？!?；;：:、…]|(?<!\d)[,.]|[,.](?!\d)", "", text)


def _check_pointer(study):
    _require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", study.name)
             and len(study.pointer) <= 255, "invalid_name")
    pointer = shift.LAB / study.pointer
    _require(study.pointer not in BATCHES
             and all(study.name != old.name and study.pointer != old.pointer for old in agenda.STUDIES)
             and not os.path.lexists(pointer)
             and not any((shift.LAB / "funding").glob("*/" + pointer.with_suffix(".lock").name)),
             "used_name_or_pointer")


def _study(candidate):
    _require(type(candidate) is dict and set(candidate) == {"study", "gates"}, "invalid_candidate")
    data, gates = candidate["study"], candidate["gates"]
    _require(type(data) is dict and set(data) == STUDY_FIELDS, "invalid_study")
    for field in ("name", "title", "context", "basis"):
        _text(data[field], "invalid_" + field)
    questions = data["questions"]
    _require(type(questions) is list and questions, "invalid_questions")
    _require(type(gates) is list and len(gates) == len(questions), "gate_count")
    study = agenda.Study(**dict(data, questions=tuple(questions)))
    _check_pointer(study)
    historical = {_key(q) for items, _ in BATCHES.values() for q in items}
    historical.update(_key(q) for old in agenda.STUDIES for q in old.questions)
    seen = set()
    for i, (q, gate) in enumerate(zip(questions, gates), 1):
        _text(q, f"invalid_question_{i}")
        key = _key(q)
        _require(key, f"invalid_question_{i}")
        _require(key not in historical, f"historical_question_{i}")
        _require(key not in seen, f"duplicate_question_{i}")
        seen.add(key)
        _require(type(gate) is dict and set(gate) == GATE_FIELDS, f"invalid_gate_{i}")
        for field in sorted(GATE_FIELDS):
            _text(gate[field], f"invalid_gate_{i}_{field}")
    return study


def _envelope(study):
    # The active window can have a different task and predecessor policy.
    # Replay a registered window with its own envelope. For new questions,
    # use the original default envelope of the matching family, never the
    # last dispatched study (which may have a one-off shorter instruction).
    if study in agenda.STUDIES:
        return study
    pursuit = study.name.startswith("pursuit-")
    return next(s for s in agenda.STUDIES if bool(protocol.pursuit.config(s)) == pursuit
                and not protocol.pursuit.final_review(s))


def _peak_bytes(study, draft):
    if study.context.startswith("整链复审。"):
        # Include the actual goal, ordinal, and cumulative-review instructions.
        # A conclusive first answer can trigger a review at any position.
        try:
            return max(len(protocol._encode_body(study, q, draft)) for q in study.questions)
        except ValueError:
            raise InvalidCandidate("draft_too_large" if draft is None else "audit_too_large")
    # Preserve both levels of JSON escaping, without registering a candidate.
    body = parse(protocol.body(_envelope(study).questions[0], draft))
    prompt = parse(body["input"])
    _require(body["model"] == protocol.RATE.model and body["reasoning"] == {"effort": "max"}
             and body["max_output_tokens"] == protocol.RATE.max_tokens
             and body["service_tier"] == "default" and body["store"] is False
             and body["tools"] == [] and body["tool_choice"] == "none"
             and body["stream"] is True and body["text"] == {"format": {"type": "json_object"}}
             and prompt["format"] == "JSON", "invalid_protocol")
    body["instructions"] = study.context
    peak = 0
    for i, question in enumerate(study.questions, 1):
        body["input"] = encode(dict(prompt, question=question)).decode()
        raw = encode(body)
        _require(len(raw) <= protocol.RATE.input_limit - 1024,
                 "draft_too_large" if draft is None else "audit_too_large")
        _require(not protocol.api.PRIVATE.search(raw.decode()), f"private_input_{i}")
        peak = max(peak, len(raw))
    return peak


def preflight(candidate, *, lanes=None):
    """Check one lane by default, or a merged candidate with one lane ID per question."""
    study = _study(candidate)
    rate = protocol.RATE
    _require(rate.provider == "openai" and rate.model == "gpt-6.3-astra", "invalid_model")
    questions = len(study.questions)
    if lanes is not None:
        _require(isinstance(lanes, (list, tuple)) and len(lanes) == questions
                 and all(type(lane) is str and lane.strip() for lane in lanes), "invalid_lanes")
    # Frozen studies reserve one audit per question. New windows reserve one
    # final audit per distinct hypothesis, even when the drafts stop early.
    reviews = questions
    if study.context.startswith("整链复审。"):
        study = replace(study, lanes=tuple(lanes or ["single"] * questions))
        reviews = len(set(study.lanes))
        _require(all(study.lanes.count(k) in (4, 8) for k in set(study.lanes)), "invalid_lanes")
    calls = questions + reviews
    estimate = calls * (1000 * rate.input_nusd + 6000 * rate.output_nusd)
    bound = calls * rate.bound
    _require(budget_policy.eligible(dict(state="pending", cap=study.cap), cloud=False)
             and 0 < estimate <= bound <= study.cap, "invalid_cap")
    limit = rate.input_limit - 1024
    draft = _peak_bytes(study, None)
    # Only the real draft can establish audit admissibility. Show whether a
    # typical 600-character Chinese answer fits, without imposing a new quota.
    claim = "原命题已证：a" if study.context.startswith("整链复审。") else "a"
    audit = _peak_bytes(study, dict(claim=claim, proof="b", limit="c"))
    return dict(ok=True, preflight_only=True, candidate_sha256=digest(encode(candidate)),
                questions=questions, max_calls=calls, model=rate.model,
                reasoning_effort="max", estimate_nusd=estimate, bound_nusd=bound, cap_nusd=study.cap,
                input_limit_bytes=limit, peak_draft_bytes=draft,
                audit_sample_600_cjk_fits=audit - 3 + 600 * 3 <= limit)


def _read(filename):
    path = Path(filename)
    if path.is_absolute():
        path = path.relative_to(ROOT)
    _require(".." not in path.parts and path.suffix == ".json", "invalid_path")
    # Walk by directory descriptor to exclude symlinked parents as well as
    # symlink/FIFO targets, even if a directory entry changes during the read.
    with ExitStack() as stack:
        parent = None
        for part in (ROOT, *path.parts[:-1]):
            parent = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
        info = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        _require(stat.S_ISREG(info.st_mode), "invalid_file")
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        with os.fdopen(fd, "rb") as source:
            _require(os.path.samestat(info, os.fstat(fd)) and info.st_size <= MAX_FILE_BYTES, "invalid_file")
            raw = source.read(MAX_FILE_BYTES + 1)
            _require(len(raw) <= MAX_FILE_BYTES, "invalid_file")
    return parse(raw)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读预检下一批候选，正式开工仍须重新核对全部门禁。")
    parser.add_argument("candidate", help="项目内普通 JSON 文件，路径相对于项目根目录")
    try:
        result = preflight(_read(parser.parse_args(argv).candidate))
    except InvalidCandidate as exc:
        result = dict(ok=False, preflight_only=True, error=str(exc))
    except (OSError, TypeError, ValueError, RecursionError, OverflowError, KeyError):
        result = dict(ok=False, preflight_only=True, error="invalid_file_or_protocol")
    print(encode(result).decode())
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
