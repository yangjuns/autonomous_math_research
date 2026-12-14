"""Standalone read-only evaluator. One JSON snapshot in, one recommendation out."""

import json
import sys
from collections import Counter, defaultdict


def metrics(events, starts, seconds):
    finished = [r for r in events if r["outcome"] != "started"]
    checked = {
        r["evidence"]
        for r in finished
        if r["verification"] in ("kernel-checked proof", "replayed witness")
    }
    cost = sum(r["cents"] for r in finished)
    groups = defaultdict(list)
    for r in finished:
        if r["tactic"] == "literature" and r["cents"] and r["outcome"] == "success":
            groups[r["inputs"]].append(r)
    waste = [r for g in groups.values() for r in g[1:]]
    reviews = [r for r in finished if r["tactic"] in ("review", "replay", "lean")]
    return {
        "outcomes": dict(Counter(r["outcome"] for r in finished)),
        "verified": len(checked),
        "cents": cost,
        "verified_per_hour": 3600 * len(checked) / seconds if seconds > 0 else None,
        "verified_per_dollar": 100 * len(checked) / cost if cost else None,
        "retry_ids": [
            r["attempt"]
            for r in finished
            if r["parent"]
            and r["outcome"] != "shared"
            and r["actor"] != "local computation"
        ],
        "review_wait_s": [r["wait"] for r in reviews],
        "review_ids": [r["attempt"] for r in reviews],
        "review_inputs": sorted(r["inputs"] for r in reviews),
        "check_failures": [
            r["attempt"]
            for r in reviews
            if r["outcome"] != "success" and r["outcome"] != "refuted"
        ],
        "interrupted": [
            r["attempt"] for r in finished if r["outcome"] == "interrupted"
        ],
        "seconds_by_tactic": {
            t: sum(r["at"] - starts[r["attempt"]] for r in finished if r["tactic"] == t)
            for t in sorted({r["tactic"] for r in finished})
        },
        "requests": sorted(
            r["inputs"] for r in finished if r["tactic"] == "literature"
        ),
        "searches": sorted(
            {
                r["inputs"]
                for r in finished
                if r["tactic"] == "literature" and r["outcome"] in ("success", "shared")
            }
        ),
        "duplicate_cents": sum(r["cents"] for r in waste),
        "duplicates": [
            [r["attempt"] for r in g] for g in groups.values() if len(g) > 1
        ],
    }


def evaluate(snapshot):
    starts = {
        r["attempt"]: r["at"] for r in snapshot["history"] if r["outcome"] == "started"
    }
    period = [r for r in snapshot["history"] if r["seq"] > snapshot["previous"]]
    current = [r for r in period if r["version"] == snapshot["version"]]
    m = metrics(current, starts, snapshot["seconds"])
    report = {
        "metrics": m,
        "version": snapshot["version"],
        "period": [snapshot["since"], snapshot["now"]],
        "by_version": {
            str(v): metrics(
                [r for r in period if r["version"] == v], starts, snapshot["seconds"]
            )
            for v in {r["version"] for r in period}
        },
        "baseline": snapshot["baseline"],
        "proposal": None,
        "effects": [],
        "finding": "No completed attempts this period."
        if not m["outcomes"]
        else "No demonstrated duplicate search charges.",
        "recommendation": "Keep measuring matched workloads. Independent checks must remain separate.",
        "gaps": "Operational outcomes alone cannot measure verifier accuracy. Use held-out controls.",
    }
    report["model_balance"] = snapshot.get("model_balance")
    if trial := snapshot.get("verifier"):
        report["verifier"] = trial
        report["gaps"] = (
            "The latest verifier passed its frozen controls. Rotate exposed cases."
            if trial["passed"]
            else "The latest verifier failed calibration. Keep research trials on hold."
        )
    prior = snapshot["baseline"]
    if prior:
        report["comparison"] = {
            "verified_delta": m["verified"] - prior["verified"],
            "cost_delta_cents": m["cents"] - prior["cents"],
            "matched_search_demand": m["requests"] == prior.get("requests", []),
        }
    if m["review_wait_s"]:
        longest = max(range(len(m["review_ids"])), key=m["review_wait_s"].__getitem__)
        report["longest_review_wait"] = {
            "attempt": m["review_ids"][longest],
            "seconds": m["review_wait_s"][longest],
        }
    if m["check_failures"] or m["interrupted"]:
        report["recommendation"] = (
            "Inspect failed checks and interrupted attempts before changing the workflow."
        )
    if m["duplicates"]:
        report["finding"] = (
            f"Repeated paid searches cost {m['duplicate_cents']} extra cents."
        )
        if not snapshot["shared"]:
            report["proposal"] = {
                "change": "share-exact-search",
                "section": "§7 Controller policy, step 2",
                "base": snapshot["version"],
                "design": snapshot["design_hash"],
                "current": "Each literature request reserves separately.",
                "revision": "Atomically reuse identical frozen literature requests in this workflow version. Never share independent checks.",
                "roles": ["controller", "literature"],
                "evidence": m["duplicates"],
                "baseline": m,
                "benefit_cents": m["duplicate_cents"],
                "cost": "One indexed lookup per request",
                "risks": "Incomplete fingerprints could conflate different source snapshots.",
                "test": "Replay matched requests. Reduce duplicate charges to zero while preserving independent reviews and recovery.",
                "rollback": "Request owner approval to restore separate reservations.",
            }
    for deployed in snapshot["changes"]:
        old = deployed["baseline"]
        status = "needs more evidence"
        if (
            old["requests"] == m["requests"]
            and old["searches"] == m["searches"]
            and m["searches"]
        ):
            if (
                old["review_inputs"] != m["review_inputs"]
                or len(m["interrupted"]) > len(old["interrupted"])
                or len(m["check_failures"]) > len(old["check_failures"])
                or m["verified"] < old["verified"]
                or m["cents"] > old["cents"]
                or m["duplicate_cents"]
            ):
                status = "regression"
            elif m["cents"] < old["cents"]:
                status = "helped"
        report["effects"].append(
            {
                "revision": deployed["id"],
                "status": status,
                "saved_cents": old["cents"] - m["cents"]
                if status != "needs more evidence"
                else None,
            }
        )
    return report


if __name__ == "__main__":
    print(json.dumps(evaluate(json.load(sys.stdin))))
