"""Read-only checks of follow-up receipts. No model text or mathematical ratings."""
import argparse
from dataclasses import dataclass
from pathlib import Path
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lab import shift
from lab.store import digest, encode
from tools import analysis_status, separation_status as status, study_receipts


@dataclass(frozen=True)
class Batch:
    pointer: str
    key: str


@dataclass(frozen=True)
class Followup:
    parent: Batch
    index: int
    draft_sha256: str
    audit_sha256: str
    child: Batch
    indices: tuple[int, ...]


CROSS_ENCODING = Batch("separation-cross-encoding.json",
                       "c8e57112b94590027bf9b32be507204195d9e6f1bb87e3b66de78e0b603a25eb")
BLOCK_SELECTION = Batch("separation-block-selection.json",
                        "63b006d09efd2aeb9bba2c849e5e675bf71b52f41ecac47c6884e9c2654c0ab5")

# Pin the complete signed plans (including ordered questions) and the two
# digest(encode(row[stage])) values from the selected parent, never live hashes.
LINKS = (
    Followup(CROSS_ENCODING, 4,
             "671120d383f04d354f9a0c07346b022edb55e4fce657a92a4de6cc25066ea8d8",
             "7b29f1a8b900e52eb086e0f2e6a9d2d1f9a2ed87cf039ba4434744fb38135c62",
             BLOCK_SELECTION, tuple(range(1, 9))),
)


def _load(batch, now):
    """Keep private answers inside one read. Cross-check timing against the same calls."""
    pointer = shift.LAB / batch.pointer
    status._require(batch.pointer in status.BATCHES and status._read(pointer) == batch.key)
    root, plan, decision = status._approval(pointer, batch.key, now)
    ledger = status._ledger(root, decision)[0]
    report, rows = study_receipts.load_study(pointer, now=now)
    status._require(status._read(pointer) == batch.key and rows
                    and [r["question"] for r in rows] == plan["questions"]
                    and all(r["index"] == i for i, r in enumerate(rows, 1)))
    calls = {c["id"]: c for c in report["calls"]}
    status._require(len(calls) == len(ledger) == len(report["calls"]))
    return rows, calls, ledger


def _times(batch, data, row, stage, now):
    """A public call start can fall back to the reservation. Require a real send."""
    _, calls, ledger = data
    op = digest(encode([status.grant.GRANT, row["question"], stage]))
    tag = digest(encode([f"funding/{batch.key}/trial", op]))[:10]
    call, entry = calls[tag], ledger[op]
    end = entry["finished"]
    status._require(call["stage"] == status.STAGES[stage] and call["end"] == end
                    and call["state"] == row[stage + "_state"])
    sent, _, _ = status._timing(shift.LAB / "funding" / batch.key, op, entry["start"], end or now)
    status._require(sent is not None and 0 < sent == call["start"] <= now)
    if call["state"] != "success":
        return sent, None
    status._require(sent <= end <= now and entry["settled"] <= now)
    return sent, max(end, entry["settled"])


def _parent(link, data, now):
    status._require(link.parent.key != link.child.key and type(link.index) is int and link.index > 0)
    row = data[0][link.index - 1]
    for stage, expected in (("draft", link.draft_sha256), ("audit", link.audit_sha256)):
        status._require(row[stage + "_state"] == "success" and row[stage] is not None
                        and digest(encode(row[stage])) == expected)
    _, draft_end = _times(link.parent, data, row, "draft", now)
    audit_sent, audit_end = _times(link.parent, data, row, "audit", now)
    status._require(draft_end <= audit_sent)
    return audit_end


def _check(link, studies, now):
    try:
        received = _parent(link, studies[link.parent], now)
    except analysis_status.ERRORS:
        received = None
    rows, sent = [], []
    child = studies.get(link.child)
    for i in link.indices:
        item = dict(index=i, draft_state="unknown", audit_state="unknown", after_parent=None)
        rows.append(item)
        if child is None or type(i) is not int or not 1 <= i <= len(child[0]):
            continue
        row = child[0][i - 1]
        for stage in ("draft", "audit"):
            state = row[stage + "_state"]
            item[stage + "_state"] = "received" if state == "success" else state
        if row["draft_state"] == "unsent":
            continue
        try:
            start, _ = _times(link.child, child, row, "draft", now)
        except analysis_status.ERRORS:
            continue
        sent.append(start)
        if received is not None:
            item["after_parent"] = received < start
    complete = bool(rows) and len(sent) == len(rows) == len(set(link.indices))
    first = min(sent) if complete else None
    ordered = received < first if received is not None and first is not None else None
    return dict(parent_batch=link.parent.key[:12], parent_index=link.index,
                child_batch=link.child.key[:12], parent_received_at=received,
                first_sent=first, ordered=ordered, rows=rows)


def read(now=None):
    """Only a matched parent and observed sends for every child can yield ordered=True."""
    now = time.time() if now is None else now
    studies = {}
    for batch in dict.fromkeys(b for link in LINKS for b in (link.parent, link.child)):
        try:
            studies[batch] = _load(batch, now)
        except analysis_status.ERRORS:
            continue
    return dict(links=[_check(link, studies, now) for link in LINKS],
                note="仅核对收件与先后顺序。仅当人工核实取得更强结果后，才能认定数学进展。")


def main(argv=None):
    argparse.ArgumentParser(description="按原题核对跨批追问的本地收件，不评判数学进展。").parse_args(argv)
    result = read()
    print(encode(result).decode())
    return 0 if result["links"] and all(link["ordered"] is True for link in result["links"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
