"""Record one independently checked hypothesis without waiting for other lanes.

Run python3 -B -m tools.hypothesis_verdict --inspect --window NAME --id LANE
with optional --review NOTE.md to obtain hashes. To record the decision, omit
--inspect and provide the review, both checked hashes, owner, reviewer, action,
finding and next step. This command cannot approve a grant or award proof credit.
"""
import argparse
import fcntl
import os
import re
import sys
import tempfile
import time
import unicodedata

from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import hypothesis_cycle as cycle, hypothesis_status as hs, pursuit, separation_agenda, study_receipts


ACTIONS = ("continue", "replace", "refuted", "formalize")


class Refused(ValueError):
    """Only fixed messages may reach the CLI."""


def _require(ok, message):
    if not ok:
        raise Refused(message)


def _lane(window, lane):
    """The approved study binds the frozen window, including every reserve lane."""
    study, = (s for s in separation_agenda.REGISTERED if s.name == window and s.name.startswith("pursuit-"))
    archive = cycle.ROOT / "study-batches" / (study.name + ".window")
    manifest, = (cycle.ROOT / "study-registry").glob("*-" + study.manifest + ".json")
    pointer = shift.LAB / study.pointer
    pins = {p: hs._bytes(p) for p in (archive, manifest, pointer)}
    name, steps, _ = hs._metadata(pins[archive])
    hs._check_order(study, steps)
    plan = parse(pins[archive])
    checkpoint = digest(pins[archive])
    gates = parse(pins[manifest])["candidate"]["gates"]
    _require(name == window and lane in steps and digest(pins[manifest]) == study.manifest
             and len(gates) == len(study.questions)
             and all(checkpoint in g["evidence"].split() for g in gates)
             and re.fullmatch("[0-9a-f]{64}", parse(pins[pointer])), "窗口、题序或签批凭据不匹配")
    # This reader validates the approval, transaction, request inputs, costs and original replies.
    report, rows = study_receipts.load_study(pointer)
    mode = plan.get("review_mode")
    final = mode == "final"
    _require(report and report.get("state") in ("active", "ready", "stopped", "done")
             and mode in (None, "final") and report.get("review_mode") == mode
             and final == study.context.startswith("整链复审。")
             and (not final or plan["context"] == study.context)
             and len(rows) == len(study.questions)
             and all(type(r["index"]) is int and r["index"] == i and r["question"] == q
                     for i, (r, q) in enumerate(zip(rows, study.questions), 1)), "原始稿审或复审模式未核实")
    selected = [r for r, key in zip(rows, study.lanes) if key == lane]
    complete = cycle.final_receipt(selected) is not None if final else all(cycle.paired(r) for r in selected)
    failed = None if complete else cycle.failed_receipt(selected, final=final)
    _require(complete or failed is not None, "本条假设的复审尚无可核实的终态")
    if complete and not final:
        # Legacy receipts can omit the two status keys, never the actual answers.
        _require(all(cycle._received(dict(draft_state="success", audit_state="success") | row, stage)
                     for row in selected for stage in ("draft", "audit")), "逐问稿审正文不完整")
    info = dict(window=window, id=lane, receipt_hash=digest(encode(selected)), replace_only=failed is not None,
                row_hashes=[dict(index=r["index"], sha256=digest(encode(r))) for r in selected])
    if final:
        info["review_mode"] = "final"
    if failed is not None:
        info["failed_index"] = failed["index"]
    return info, pins, study.questions, selected


def _evidence(review):
    _require(type(review) is str and re.fullmatch(r"[\w-][\w.-]*\.md", review)
             and not hs.PRIVATE.search(review), "须指定 docs 下的 Markdown 文件名")
    path = cycle.ROOT / review
    raw = hs._bytes(path)
    note = raw.decode("utf-8")
    _require(note.strip() and not hs.PRIVATE.search(note) and "\0" not in note, "复核材料无效或含敏感信息")
    return path, raw, note


def _unchanged(pins):
    _require(all(hs._bytes(p) == raw for p, raw in pins.items()), "输入已变更，须重新核对")


def inspect(window, lane, review=None):
    info, pins, _, _ = _lane(window, lane)
    if review:
        path, raw, _ = _evidence(review)
        pins[path] = raw
        info["audit_hash"] = digest(raw)
    _unchanged(pins)
    return info


def _verify(info, note, record, questions):
    owner, reviewer = record["owner"], record["reviewer"]
    _require(record["action"] in ACTIONS and (not info["replace_only"] or record["action"] == "replace"),
             "该终态不允许此处置")
    _require(all(type(v) is str and re.fullmatch(r"[\w][\w.-]{0,63}", v) for v in (owner, reviewer))
             and len({unicodedata.normalize("NFKC", v).casefold() for v in (owner, reviewer)}) == 2
             and re.search(r"(?<![A-Za-z0-9_-])" + re.escape(reviewer) + r"(?![A-Za-z0-9_-])", note),
             "主审与核验人须不同，核验人须在证据中署名")
    _require(all(pursuit._safe(v) and v.isprintable() and not hs.LOCAL_PATH.search(v)
                 and not any(q in v for q in questions)
                 for v in (owner, reviewer, record["finding"], record["next"])), "登记字段为空或不宜公开")
    hashes = set(re.findall(r"(?<![A-Za-z0-9_])[0-9a-f]{64}(?![A-Za-z0-9_])", note))
    _require(record["receipt_hash"] == info["receipt_hash"]
             and (info["receipt_hash"] in hashes or all(row["sha256"] in hashes for row in info["row_hashes"])),
             "证据须对应本条完整摘要或全部行摘要，含跳过行")


def _existing(record):
    """A stale or damaged decision is not permission to write another one."""
    window = record["window"]
    prior = None
    for path in cycle.DECISIONS.glob(window + "-*.json"):
        raw = hs._bytes(path)
        saved = parse(raw)
        _require(path.name == saved["window"] + "-" + digest(raw) + ".json", "原登记文件摘要异常")
        if saved["window"] == window and saved["id"] == record["id"]:
            at = saved.get("at")
            _require(prior is None and type(at) in (int, float) and at > 0 and saved == dict(record, at=at),
                     "该假设已有不同处置，禁止重复登记")
            prior = path.name
    return prior


def register(window, lane, *, owner, reviewer, review, action, finding, next_step, receipt_hash, audit_hash):
    """Serialize by directory since timestamps make the final names content-dependent."""
    directory = cycle.DECISIONS
    _require(directory == cycle.ROOT / "hypothesis-reviews" and directory.resolve() == directory,
             "登记目录路径异常")
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        info, pins, questions, selected = _lane(window, lane)
        path, raw, note = _evidence(review)
        pins[path] = raw
        _require(digest(raw) == audit_hash, "复核 Markdown 摘要不匹配")
        record = dict(window=window, id=lane, owner=owner, reviewer=reviewer, review=review,
                      receipt_hash=receipt_hash, audit_hash=audit_hash, action=action, finding=finding, next=next_step)
        _verify(info, note, record, questions)
        if info["replace_only"]:
            _require(cycle._replacement(record, raw, selected, final=info.get("review_mode") == "final"),
                     "须核实失败行摘要、无有效复审及改派依据")
        existing = _existing(record)
        _unchanged(pins)
        if existing:
            return dict(state="unchanged", file=existing)
        data = encode(dict(record, at=time.time()))
        filename = window + "-" + digest(data) + ".json"
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".pending-") as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            _require(os.path.samestat(os.fstat(fd), directory.lstat()), "登记目录已变更")
            _unchanged(pins)
            # Readers see complete bytes only. A competing file is never replaced.
            os.link(tmp.name, filename, dst_dir_fd=fd)
        os.fsync(fd)
        return dict(state="recorded", file=filename)
    finally:
        os.close(fd)


def main(argv=None):
    parser = argparse.ArgumentParser(description="登记单条独立复核，不改变签批或证明进度。", allow_abbrev=False)
    parser.add_argument("--window", required=True, help="已签批窗口名")
    parser.add_argument("--id", dest="lane", required=True, help="单条假设编号")
    parser.add_argument("--review", help="docs 根目录下的复核 Markdown 文件名")
    parser.add_argument("--inspect", action="store_true", help="仅读取待核对的摘要")
    parser.add_argument("--owner", help="主审编号")
    parser.add_argument("--reviewer", help="独立核验人编号")
    parser.add_argument("--audit-hash", help="复核 Markdown 的 SHA-256")
    parser.add_argument("--receipt-hash", help="按签批题序编码整条假设全部行的 SHA-256")
    parser.add_argument("--action", choices=ACTIONS)
    parser.add_argument("--finding")
    parser.add_argument("--next", dest="next_step")
    args = vars(parser.parse_args(argv))
    readonly = args.pop("inspect")
    try:
        if readonly:
            _require(all(v is None for k, v in args.items() if k not in ("window", "lane", "review")),
                     "只读查询仅可指定窗口、假设和可选的证据文件")
            result = inspect(args["window"], args["lane"], args["review"])
        else:
            _require(all(args.values()), "登记须指定主审、核验人、证据文件、两项摘要、处置、结论和下一步")
            result = register(**args)
    except Refused as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except hs.ERRORS:
        print("窗口、回执、证据文件或登记目录无法核实，请核对原件。", file=sys.stderr)
        return 1
    print(encode(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
