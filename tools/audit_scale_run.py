"""Recheck one frozen batch entirely offline and print aggregate evidence only."""

import argparse
import json
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent_monitor
import funding
from lab.store import digest
from tools import local_controls, scale_trials


def audit(key):
    path, plan = funding.load(funding.ROOT, key)
    if not plan.get("scale") or plan["questions"] != list(scale_trials.QUESTIONS):
        raise ValueError("unexpected question set")
    report = funding.read(path / "summary.json")
    dispatch = funding.read(path / "dispatch.json")
    if len(dispatch) != 100 or len(report["answers"]) != 100:
        raise ValueError("missing tasks")
    with closing(agent_monitor.readonly(path / "trial/lab.db")) as db:
        calls = {op: (start, end, cost, result) for op, start, end, cost, result in db.execute("""
            SELECT m.id,h.at,m.settled,m.cost,m.result
            FROM model_calls m JOIN history h ON m.id=h.attempt AND h.outcome='started'
        """)}
    intervals = []
    groups = defaultdict(lambda: dict(total=0, returned=0, passed=0, improved=0, better=0))
    for i, (answer, check) in enumerate(zip(report["answers"], report["checks"], strict=True)):
        op = answer["operation"]
        start, end, cost, result = calls[op]
        if dispatch[op] != i or result != answer["result"] or end is None or cost is None:
            raise ValueError("incomplete or mismatched ledger entry")
        intervals.append(dict(start=start, end=end, state="done"))
        if not isinstance(result, str) or len(result) != 64 or not set(result) <= set("0123456789abcdef"):
            raise ValueError("invalid result identifier")
        response = (path / "trial/objects" / result).read_bytes()
        if digest(response) != result:
            raise ValueError("changed response")
        returned = answer["state"] == "unverified"
        if returned and scale_trials.review(i, json.loads(response)) != check:
            raise ValueError("check mismatch")
        if not returned and check["passed"]:
            raise ValueError("invalid credit")
        group = groups[scale_trials.TASKS[i][1].__name__]
        group["total"] += 1
        group["returned"] += int(returned)
        group["passed"] += int(check["passed"])
        group["improved"] += int(check.get("improved", False))
    for comparison in local_controls.compare(key):
        groups[comparison["family"]]["better"] += int(comparison["outcome"] == "better")
    peak = agent_monitor.batch_stats(intervals, dict(plan, state="finished"))["peak"]
    paid = sum(call[2] for call in calls.values())
    if paid != report["root_balance"]["spent_nusd"]:
        raise ValueError("settlement mismatch")
    return dict(batch=key[:12], peak=peak, elapsed=report["elapsed"], spent_nusd=paid, groups=groups)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key")
    print(json.dumps(audit(parser.parse_args().key), indent=2))
