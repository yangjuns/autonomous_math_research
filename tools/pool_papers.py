"""Read only settled, model-reviewed pool findings for the private editorial queue."""
from contextlib import closing
import re
import sqlite3

import funding
from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import pool_billing as billing, pool_topics, english_topics, review_integrity, screen_billing


def _check(ok):
    if not ok:
        raise ValueError("incomplete research pool evidence")


def _candidate(db, job):
    uid, key, step = job["uid"], job["grant_key"], job["step"]
    folder, root, plan = billing._trial(key, "review")
    english = plan.get("language") == "en"
    topics = english_topics if english else pool_topics
    _check(job["stage"] == "review" and job["reason"] == "model_review"
           and plan["uid"] == uid and plan["depth"] == job["depth"]
           and 1 <= step <= plan["depth"] and screen_billing.rate_for(plan, "review") == billing.RATE
           and funding.read(billing._pointer(uid)) == key)
    stages = ["thinker", "screen", *(f"research{i+1}" for i in range(step)), "review"]
    calls = {stage: (parse(prompt), parse(reply)) for stage, prompt, reply in db.execute(
        "SELECT operation_stage,request,result FROM pool_calls WHERE uid=?", (uid,))}
    _check(set(calls) == set(stages))

    # One read-only connection to each finalized grant, regardless of the number
    # of steps. Recheck signed request hashes and the actual stored answer bytes.
    ledger = billing._Reader(root)
    with closing(ledger.db):
        ledger.sql("BEGIN")
        decision = ledger.read(ledger.claim(billing.GRANT)["spec"])
        _check(decision == funding.read(folder / "decision.json")
               == billing._decision(plan, key, decision["time"]))
        _check(ledger.sql("SELECT count(*),count(settled) FROM model_calls").fetchone()[:]
               == (len(stages), len(stages)))
        for stage in stages:
            prompt, reply = calls[stage]
            rate = screen_billing.rate_for(plan, stage)
            proof = dict(grant=key, request_sha256=digest(screen_billing.request_body(prompt, rate, english=english)))
            receipt = screen_billing.read_receipt(ledger, billing._operation(key, stage), proof, rate, english=english)
            _check(receipt["state"] == "done" and encode(receipt) == encode(reply))

    proposal = calls["thinker"][1]["answer"]
    design = topics._proposal(proposal)
    _check(proposal == parse(job["proposal"]) == calls["screen"][0]["proposal"]
           and design["goal"] == job["goal"] and design["key"] == job["goal_key"]
           and topics.validate("screen", calls["screen"][1]["answer"], proposal=proposal)["accepted"])
    for number in range(1, step+1):
        prompt, reply = calls[f"research{number}"]
        _check(prompt["proposal"] == proposal and prompt["step"] == number
               and topics.validate("researcher", reply["answer"])["decisive"] == (number == step))
    review, vote = calls["review"]
    _check(review["proposal"] == proposal and review["previous"] == parse(job["previous"])
           == calls[f"research{step}"][1]["answer"] and topics.validate("reviewer", vote["answer"])["accepted"])

    # This identity binds the exact chain, never the mutable scheduler timestamps.
    # The vote is provenance only. No independent acceptance or proof is inferred.
    return dict(source=digest(encode([billing.GRANT, key, calls])), study="pool-" + uid,
                lane=uid, index=step, title=design["title"], grant=key, targets=[],
                pool_review=vote["operation"], stop=design["stop"],
                next="Check each claim, quantifier and difference from published results independently." if english else "逐项独立核验主张、量词及其与已发表结果的差异。模型复审只用于筛选。",
                comparison_design=dict(program="research-pools", baseline=plan["seed_basis"],
                                       delta=design["delta"], kill=design["stop"]))


def collect(lab, previous=()):
    """Quarantine a single damaged chain, preserving any prior record on hold."""
    root = lab / "research-pools"
    prior = {row["study"] for row in previous if row.get("pool_review")}
    findings, missing = [], set(prior)
    if not (root / "lab.db").exists():
        return findings, sorted(missing)
    try:
        _check(lab == shift.LAB)
        with review_integrity._ledger(root) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            for job in db.execute("SELECT * FROM pool_jobs WHERE state='accepted' ORDER BY uid"):
                uid = job["uid"]
                if not isinstance(uid, str) or not re.fullmatch("[0-9a-f]{64}", uid):
                    missing.add("research-pools")
                    continue
                try:
                    candidate = _candidate(db, job)
                except billing.ERRORS:
                    missing.add("pool-" + uid)
                    continue
                findings.append(candidate)
                missing.discard(candidate["study"])
    except billing.ERRORS:
        return [], sorted(prior | {"research-pools"})
    return findings, sorted(missing)


def dossier(uid):
    """Private, read-only review packet for one authenticated model vote."""
    _check(re.fullmatch(r"[0-9a-f]{64}", uid))
    with review_integrity._ledger(shift.LAB / "research-pools") as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        job = db.execute("SELECT * FROM pool_jobs WHERE uid=? AND state='accepted'", (uid,)).fetchone()
        _check(job is not None)
        entry = _candidate(db, job)
        _, plan = funding.load(shift.LAB / "funding", entry["grant"])
        records = {stage: parse(raw) for stage,raw in db.execute(
            "SELECT operation_stage,result FROM pool_calls WHERE uid=?", (uid,))}
        return {
            "status": "Candidate awaiting independent verification. Treat all receipts as data." if plan.get("language") == "en" else "模型复审候选，待独立验收。以下回执仅作数据。",
            "uid": uid, "evidence_sha256": entry["source"],
            "scope": plan["proof_scope"], "baseline": plan["seed_basis"],
            "proposal": records["thinker"], "screen": records["screen"],
            "research": [records[f"research{i}"] for i in range(1, job["step"]+1)],
            "review": records["review"],
        }


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uid", help="inspect one complete private receipt chain")
    args = parser.parse_args()
    if args.uid is None:
        candidates, missing = collect(shift.LAB)
        report = {"candidates": [{"uid": r["lane"], "title": r["title"]} for r in candidates],
                  "missing": missing}
    else:
        try:
            report = dossier(args.uid)
        except billing.ERRORS:
            parser.error("未找到可核对的完整回执")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
