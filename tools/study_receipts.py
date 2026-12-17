"""Local receipt inspection. Run python3 -m tools.study_receipts [pointer] for counts only."""
import argparse
import math
from pathlib import Path
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lab import shift
from lab.store import digest, encode
from tools import analysis_status, separation_status as status


def _select(pointer):
    if pointer is None:
        return status._pointer()
    path = Path(pointer)
    if path.parent == Path("."):
        path = shift.LAB / path
    else:
        path = path.absolute()
    status._require(path.parent == shift.LAB and path.name in status.BATCHES)
    return path


def _indices(report):
    """Validate the report's one-based question numbers before assigning any answers."""
    def read(name):
        values = report.get(name + "_indices", ())
        status._require(type(values) in (list, tuple)
                        and all(type(i) is int and 1 <= i <= report["total"] for i in values)
                        and len(values) == len(set(values)))
        count = "early_finished" if name == "concluded" else name
        if count != "cut_short" or count in report:
            n = report.get(count, 0)
            status._require(type(n) is int and n == len(values))
        return set(values)

    marks = {}
    for name in ("skipped", "intermediate", "concluded", "cut_short"):
        for index in read(name):
            status._require(report["independent"] is True and index not in marks
                            and (name == "skipped" or index < report["total"]))
            marks[index] = name
    # Each early termination has at least one omitted question. Exact lane
    # membership is checked against the signed order by the queue reader.
    status._require(sum(v in ("concluded", "cut_short") for v in marks.values())
                    <= report.get("skipped", 0))
    # A failed input check can also end an early audit. Legacy reports derive
    # inadmissibility from the original per-question review envelope.
    invalid = read("inadmissible") if "inadmissible_indices" in report else None
    return marks, invalid


def _check_marks(rows, marks, invalid):
    for row in rows:
        i, draft, audit = row["index"], row["draft_state"], row["audit_state"]
        mark = marks.get(i)
        status._require((mark == "skipped") == (draft == "skipped")
                        and (mark == "intermediate") == (audit == "deferred"))
        if invalid is not None:
            status._require((i in invalid) == (audit == "inadmissible"))
        if mark == "intermediate":
            status._require(draft == "success")
        if mark == "concluded":
            status._require(draft == audit == "success")
        if mark == "cut_short":
            status._require(draft == "success" and audit in ("failed", "inadmissible"))


def _receipts(root, questions, ledger, report):
    source = str(root.relative_to(shift.LAB))
    calls = {call["id"]: call for call in report["calls"]}
    # The public call tags are shortened. Reject collisions before linking any text.
    status._require(len(calls) == len(report["calls"]) == len(ledger))
    marks, invalid = _indices(report)
    rows = []
    for index, question in enumerate(questions, 1):
        item = dict(index=index, question=question, draft=None, audit=None,
                    draft_state="unsent", audit_state="unsent")
        if marks.get(index) == "skipped":
            item["draft_state"] = "skipped"
            rows.append(item)
            continue
        for stage, title in status.STAGES.items():
            operation = digest(encode([status.grant.GRANT, question, stage]))
            if operation not in ledger:
                if stage == "audit" and marks.get(index) == "intermediate":
                    item["audit_state"] = "deferred"
                elif stage == "audit" and invalid is not None:
                    if index in invalid:
                        item["audit_state"] = "inadmissible"
                elif stage == "audit" and report["independent"]:
                    try:
                        status.grant.protocol.body(question, item["draft"])
                    except ValueError:
                        item["audit_state"] = "inadmissible"
                break
            tag = digest(encode([source, operation]))[:10]
            call = calls.pop(tag)
            status._require(call["stage"] == title and call["state"] in
                            ("success", "inflight", "held", "failed", "rejected"))
            item[stage + "_state"] = call["state"]
            if call["state"] != "success":
                break
            answer = status._answer(root, ledger[operation])
            status._require(answer is not None)
            item[stage] = answer
        rows.append(item)
    _check_marks(rows, marks, invalid)
    status._require(not calls and len(rows) == report["total"]
                    and sum("rejected" in (r["draft_state"], r["audit_state"]) for r in rows)
                    == report.get("rejected", 0)
                    and sum(r["draft_state"] == "skipped" for r in rows) == report.get("skipped", 0)
                    and sum(r["draft"] is not None for r in rows) == report["drafts"]
                    and sum(r["audit"] is not None for r in rows) == report["reviews"]
                    and sum(r["audit_state"] == "inadmissible" for r in rows) == report["inadmissible"])
    return rows


def load_study(pointer=None, now=None):
    """Return the checked report and private answers in signed question order.

    A success means that a reply was received and billed, including a reply that
    rejects the draft. This function makes no judgment about the mathematics.
    """
    try:
        selected = _select(pointer)
        if selected is None:
            return None, []
        now = time.time() if now is None else now
        status._require(type(now) in (int, float) and math.isfinite(now))
        key = status._read(selected)
        root, plan, decision = status._approval(selected, key, now)
        # The dashboard verifier owns its own read transaction. Compare the full
        # ledger on either side so a concurrent settlement cannot mix two cuts.
        before = status._ledger(root, decision)
        report = status._report(selected, key, now)
        rows = _receipts(root, plan["questions"], before[0], report)
        status._require(status._ledger(root, decision) == before
                        and status._approval(selected, key, now) == (root, plan, decision)
                        and status._read(selected) == key
                        and (pointer is not None or status._pointer() == selected))
        return report, rows
    except analysis_status.ERRORS:
        return {"state": "unknown"}, []


def main(argv=None):
    parser = argparse.ArgumentParser(description="仅显示本地收件状态。已收件不代表数学结论通过验收。")
    parser.add_argument("pointer", nargs="?", help="已登记的批次指针文件名，默认使用当前批次")
    args = parser.parse_args(argv)
    report, rows = load_study(args.pointer)
    fields = ("state", "total", "drafts", "reviews", "failed", "inadmissible",
              "intermediate", "early_finished", "cut_short", "rejected", "skipped",
              "active", "held", "peak", "spent", "reserved", "first_sent", "at")
    summary = {k: report[k] for k in fields if k in report} if report else None
    # A received audit can reject the draft. Never present its transport status as approval.
    public = [{k: "received" if row[k] == "success" else row[k]
               for k in ("index", "draft_state", "audit_state")} for row in rows]
    print(encode(dict(report=summary, rows=public)).decode())
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
