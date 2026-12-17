"""Read the latest signed review queue, or use --pool for all final-review windows."""
import argparse
from importlib import reload
import json
from math import isfinite
from pathlib import Path
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lab.providers import parse
from lab.store import digest, encode
from tools import hypothesis_cycle as cycle, hypothesis_status as hs, separation_agenda as agenda
from tools import separation_status as status, study_receipts


def _window(study):
    """Use the signed order and its bound window, never the candidate inbox."""
    raw = hs._bytes(hs.PLAN.parent / "study-batches" / (study.name + ".window"))
    name, steps, _ = hs._metadata(raw)
    hs._require(name == study.name)
    hs._check_order(study, steps)
    manifest, = (hs.PLAN.parent / "study-registry").glob("*-" + study.manifest + ".json")
    record = hs._bytes(manifest)
    hs._require(digest(record) == study.manifest)
    gates = parse(record)["candidate"]["gates"]
    checkpoint = digest(raw)
    hs._require(len(gates) == len(study.questions)
                and all(checkpoint in g["evidence"].split() for g in gates))
    plan = parse(raw)
    final = plan.get("review_mode") == "final"
    hs._require(final == study.context.startswith("整链复审。")
                and (not final or plan["context"] == study.context))
    return steps, final


def _received_at(calls, key, question, stage, now, *, expected="success"):
    op = digest(encode([status.grant.GRANT, question, stage]))
    tag = digest(encode([f"funding/{key}/trial", op]))[:10]
    call = calls[tag]
    end = call["end"]
    hs._require(call["stage"] == status.STAGES[stage] and call["state"] == expected
                and type(end) in (int, float) and 0 <= end <= now)
    return end


def _pending(study, key, report, rows, now):
    steps, final = _window(study)
    hs._require(report["independent"] is True and report["state"] in ("ready", "active", "done", "stopped")
                and len(rows) == report["total"] == len(study.questions)
                and all(type(r["index"]) is int and r["index"] == i and r["question"] == q
                        for i, (r, q) in enumerate(zip(rows, study.questions), 1)))
    calls = {c["id"]: c for c in report["calls"]}
    hs._require(len(calls) == len(report["calls"]))
    by_question = {r["question"]: r for r in rows}
    decisions = cycle.records(study.name, steps, by_question, final=final, include_failed=True)
    items = []
    for lane, questions in steps.items():
        if lane in decisions:
            continue
        chain = [by_question[q] for q in questions]
        state = "pending"
        if final:
            terminal = cycle.final_receipt(chain)
            if terminal is None:
                terminal = cycle.failed_receipt(chain, final=True)
                if terminal is None:
                    continue
                # A settled transport failure can only prompt reassignment.
                # It supplies no mathematical verdict, even after an early stop.
                state = "replace_only"
        else:
            if not all(cycle.paired(r) for r in chain):
                continue
            terminal = chain[-1]
        draft = _received_at(calls, key, terminal["question"], "draft", now)
        received = _received_at(calls, key, terminal["question"], "audit", now,
                                expected="failed" if state == "replace_only" else "success")
        hs._require(draft <= received)
        # The registration digest covers even the unissued suffix of an early exit.
        items.append(dict(id=lane, state=state, indices=[r["index"] for r in chain],
                          terminal_index=terminal["index"], receipt_hash=digest(encode(chain)),
                          row_hashes=[digest(encode(r)) for r in chain], draft_at=draft,
                          received_at=received, wait_s=round(now - received, 3)))
    items.sort(key=lambda item: (item["received_at"], item["terminal_index"]))
    return dict(at=now, window=study.name, state=report["state"], decisions=len(decisions),
                pending=len(items), items=items)


def _snapshot(study, pointer, now):
    key = status._read(pointer)
    report, rows = study_receipts.load_study(pointer, now=now)
    result = _pending(study, key, report, rows, now)
    hs._require(status._read(pointer) == key)
    return result


def summary(now=None):
    """Only expose validated lane IDs, counts, indices, timestamps and hashes."""
    now = time.time() if now is None else now
    try:
        hs._require(type(now) in (int, float) and 0 < now < 253402300800)
        pointer = status._pointer()
        study, = (s for s in agenda.REGISTERED if s.pointer == pointer.name and s.name.startswith("pursuit-"))
        result = _snapshot(study, pointer, now)
        hs._require(status._pointer() == pointer)
        return result
    except hs.ERRORS:
        return dict(state="unknown", window=None, decisions=None, pending=None, items=[])


def pool_summary(now=None):
    """Keep every signed final-review window visible, even after its worker exits."""
    now = time.time() if now is None else now
    if type(now) not in (int, float) or not 0 < now < 253402300800:
        return dict(windows=[], state="unknown", decisions=None, pending=None, items=[])
    windows, items = [], []
    for study in agenda.REGISTERED:
        if not (study.name.startswith("pursuit-") and study.context.startswith("整链复审。")):
            continue
        try:
            pointer = hs.shift.LAB / study.pointer
            if hs._unsigned(pointer):
                continue
            result = _snapshot(study, pointer, now)
            windows.append({k: result[k] for k in ("window", "state", "decisions", "pending")})
            items.extend(dict(item, window=study.name) for item in result["items"])
        except hs.ERRORS:
            # An unsettled read in one ledger must not hide another window's queue.
            windows.append(dict(window=study.name, state="unknown", decisions=None, pending=None))
    items.sort(key=lambda item: (item["received_at"], item["window"], item["terminal_index"]))
    complete = all(w["state"] != "unknown" for w in windows)
    return dict(at=now, windows=windows, state="ok" if complete else "unknown",
                decisions=sum(w["decisions"] for w in windows) if complete else None,
                pending=len(items) if complete else None, items=items)


def _changes(data):
    """Wall-clock time and increasing wait alone must not trigger output."""
    return (data.get("windows", data.get("window")), data["state"], data["decisions"],
            [{k: v for k, v in item.items() if k != "wait_s"} for item in data["items"]])


def _registry():
    return tuple(sorted(p.name for p in agenda.REGISTRY.glob("*.json")))


def _refresh():
    """The CLI reader owns these import-time views. No controller is contacted."""
    reload(agenda)
    reload(status.grant.protocol)  # protocol.body binds the signed question list on import
    reload(status)                 # _pointer and _approval bind the signed pointer map


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool", action="store_true", help="read all signed final-review windows")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="print one snapshot (default)")
    mode.add_argument("--watch", type=float, metavar="SECONDS", help="print only when the queue changes")
    args = parser.parse_args(argv)
    interval = args.watch
    if interval is not None and not (isfinite(interval) and interval > 0):
        parser.error("the watch interval must be positive and finite")
    last = None
    # Start from the actual imported view, including when a new manifest appeared
    # between process startup and argument parsing.
    registry = tuple(f"{i:06d}-{s.manifest}.json" for i, s in enumerate(agenda.REGISTERED, 1))
    while True:
        try:
            if interval is not None and (current_registry := _registry()) != registry:
                _refresh()
                registry = current_registry
            data = pool_summary() if args.pool else summary()
        except hs.ERRORS:
            data = dict(state="unknown", decisions=None, pending=None, items=[])
        current = _changes(data)
        if last != current:
            print(json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")), flush=True)
            last = current
        if interval is None:
            return int(data["state"] == "unknown")
        time.sleep(interval)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, BrokenPipeError):
        pass
