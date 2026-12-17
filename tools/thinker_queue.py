"""Prepare only the thinkers' highest-ranked hypotheses for the shared pool.

Use an ordinary hypothesis window with an extra "ranking" list. Each row looks
like {"id":"lane-a","rank":1,"thinker":"T1","reason":"...","independent":true}.
Ranks come from the thinkers. Unranked rows, ranks above ten and rows awaiting
independence review stay outside the window until a new selection is made.

    python3 -B -m tools.thinker_queue docs/thinker-proposals.json
    python3 -B -m tools.thinker_queue docs/thinker-proposals.json --prepare SHA256

The first command prints a read-only preview. Use its window_sha256 for the
second. The original ranking stays in a local .pool file for handoff checks. The usual
hypothesis_plan checks and separate hypothesis_handoff approval still apply.
Only the existing pool leases seats and refills them from approved work.
"""
import argparse
import fcntl
import os
import tempfile
from pathlib import Path

from lab.providers import parse
from lab.store import digest, encode
from tools import hypothesis_plan, hypothesis_status, separation_agenda, study_preflight


def _selection(source, *, legacy=False):
    items = {entry["id"]: entry for entry in source["items"]}
    if len(items) != len(source["items"]) or type(source["ranking"]) is not list:
        raise ValueError("invalid candidate list")
    ranks, seen = {}, set()
    for row in source["ranking"]:
        rank, lane = row["rank"], row["id"]
        if (type(rank) is not int or rank < 1 or rank in ranks
                or lane not in items or lane in seen
                or type(row["independent"]) is not bool
                or not all(type(row[k]) is str and row[k].strip() for k in ("thinker", "reason"))):
            raise ValueError("invalid thinker ranking")
        ranks[rank] = row
        seen.add(lane)
    ranking = [ranks[i] for i in sorted(ranks) if i <= 10 and ranks[i]["independent"]]
    if not ranking:
        raise ValueError("no eligible selection")
    selected = [items[row["id"]] for row in ranking]
    if legacy:
        return dict(source, items=selected, ranking=ranking, pool_sha256=digest(encode(source)))
    context = source['context']
    if not context.startswith(hypothesis_plan.FINAL_PREFIX):
        context = hypothesis_plan.FINAL_PREFIX + context
    return dict(source, items=selected, ranking=ranking, pool_sha256=digest(encode(source)),
                context=context, review_mode='final')


def shortlist(source):
    window = _selection(source)
    hypothesis_plan.check_depth(window)
    name, steps, _ = hypothesis_status._metadata(encode(window))
    if any(name == old.name or not steps.keys().isdisjoint(old.lanes)
           for old in separation_agenda.STUDIES):
        raise ValueError("previously registered window or lane")
    return window


def verify_selection(window, batch):
    """Recompute the exact ordered selection, including its source digest."""
    source = parse(hypothesis_status._bytes(batch / (window["name"] + ".pool")))
    # Compare canonical bytes so that e.g. true cannot stand in for rank 1.
    # Replay the last pre-cutover window byte for byte. Admission always
    # checks the current schedule independently, even for a copied pool.
    legacy = digest(encode(window)) == 'd5507e4976144a0c02c7adb45158ca2fec69eaf340b900d4adbbf5e65cb7a61a'
    if encode(_selection(source, legacy=legacy)) != encode(window):
        raise ValueError("window differs from the ranked selection")


def _replace(path, raw):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(raw)
            file.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _rollback(created):
    """Only remove files created exclusively by this attempt and still unchanged."""
    for path, original, body in reversed(created):
        try:
            if (os.path.samestat(original, path.lstat()) and path.resolve() == path
                    and path.read_bytes() == body):
                current = path.lstat()
                if (os.path.samestat(original, current) and current.st_nlink == 1
                        and current.st_ctime_ns == original.st_ctime_ns):
                    path.unlink()
        except FileNotFoundError:
            continue


def prepare(source, expected):
    """Protect pending selections and never write the active or signed window."""
    window = shortlist(source)
    raw = encode(window)
    if digest(raw) != expected:
        raise ValueError("selection changed since preview")
    current = hypothesis_status.PLAN
    path = current.with_name("hypothesis-next.json")
    directory = os.open(path.parent, os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        previous = hypothesis_status._bytes(path) if os.path.lexists(path) else None
        if previous is not None and previous != raw:
            active = hypothesis_status._bytes(current)
            if (parse(previous) != parse(active)
                    or parse(active)["name"] != separation_agenda.CURRENT.name):
                raise ValueError("another selection is pending")
        created = []
        _replace(path, raw)
        try:
            batch = hypothesis_plan.DOCS / "study-batches"
            hypothesis_plan.pin(batch / (window["name"] + ".pool"), source, created=created)
            hypothesis_plan.prepare(path, created=created)
        except Exception:
            if hypothesis_status._bytes(path) == raw:
                _rollback(created)
                if previous is None:
                    path.unlink()
                else:
                    _replace(path, previous)
            raise
    finally:
        os.close(directory)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source")
    parser.add_argument("--prepare", metavar="SHA256")
    args = parser.parse_args(argv)
    try:
        source = study_preflight._read(args.source)
        if args.prepare is not None:
            prepare(source, args.prepare)
        else:
            window = shortlist(source)
            print(encode(dict(window_sha256=digest(encode(window)), name=window["name"],
                              selected=[item["id"] for item in window["items"]],
                              questions=sum(len(item["steps"]) for item in window["items"]))).decode())
    except hypothesis_status.ERRORS:
        parser.error("invalid or changed selection, pending window or failed preflight")


if __name__ == "__main__":
    main()
