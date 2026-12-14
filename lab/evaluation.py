"""Evaluator-only helpers. Never mount the key in a worker workspace."""

import argparse
import json
import subprocess
from pathlib import Path
from random import SystemRandom
from secrets import token_hex

from .store import digest, encode


def freeze(cases):
    """Generate opaque IDs, shuffle and commit to both controls and expected reasons."""
    packet, key = [], {}
    for case in cases:
        suite = case["suite"]
        if suite not in ("written", "formal") or type(case["valid"]) is not bool:
            raise ValueError("invalid control")
        if not case["reason"].strip():
            raise ValueError("expected reason required")
        name = token_hex(16)
        packet.append({"id": name, "suite": suite, "submission": case["submission"]})
        key[name] = {"suite": suite, "valid": case["valid"], "reason": case["reason"]}
    SystemRandom().shuffle(packet)
    return packet, key


def grade(key, verdicts, *, suites=("written", "formal")):
    if verdicts.keys() - key.keys():
        raise ValueError("unknown submission")
    report = {"passed": True, "cases": {}}
    for suite in suites:
        report[suite] = {}
        for valid in (True, False):
            ids = [
                n for n, k in key.items() if k["suite"] == suite and k["valid"] == valid
            ]
            error = "false_rejections" if valid else "false_acceptances"
            counts = {
                "total": len(ids),
                "missing": 0,
                "abstain": 0,
                "timeout": 0,
                "wrong_reason": 0,
            }
            counts[error] = 0
            for n in ids:
                answer = verdicts.get(n, {})
                decision = answer.get("decision", "missing")
                if decision in ("abstain", "timeout", "missing"):
                    counts[decision] += 1
                elif decision not in ("accept", "reject"):
                    raise ValueError("unknown verdict")
                elif (decision == "accept") != valid:
                    counts[error] += 1
                elif not valid and answer.get("fault") != key[n]["reason"]:
                    counts["wrong_reason"] += 1
                report["cases"][n] = {"expected": key[n], "received": answer}
            if not ids or any(v for k, v in counts.items() if k != "total"):
                report["passed"] = False
            counts["error_rate"] = counts[error] / len(ids) if ids else None
            report[suite]["valid" if valid else "flawed"] = counts
    return report


def grade_combined(key, verdicts, checks):
    """Each synthetic flaw belongs to exactly one layer. Grade both independently."""
    from .verifier import combine, proof_verdict

    semantic_key, proof_key, proof_answers, combined = {}, {}, {}, {}
    for name, expected in key.items():
        reason = expected["reason"]
        if expected["valid"] != (reason == "ok") or reason not in {
            "ok",
            "definition",
            "quantifier",
            "assumption",
            "weakened",
            "translation",
            "term",
            "axiom",
        }:
            raise ValueError("unknown or inconsistent formal control")
        proof_error = reason in ("term", "axiom")
        semantic_key[name] = {**expected, "valid": expected["valid"] or proof_error}
        proof_key[name] = {**expected, "valid": not proof_error}
        check = checks[name]
        proof_answers[name] = proof_verdict(check)
        combined[name] = combine(verdicts.get(name, {"decision": "missing"}), check)

    semantic = grade(semantic_key, verdicts, suites=("formal",))
    proofs = grade(proof_key, proof_answers, suites=("formal",))
    report = grade(key, combined, suites=("formal",))
    report["semantic"] = semantic["formal"]
    report["proofs"] = proofs["formal"]
    report["reviewer_passed"] = semantic["passed"]
    report["proofs_passed"] = proofs["passed"]
    report["combined_passed"] = report["passed"]
    report["passed"] = report["passed"] and semantic["passed"] and proofs["passed"]
    for name, detail in report["cases"].items():
        detail["semantic_verdict"] = verdicts.get(name, {"decision": "missing"})
        detail["expected_faithful"] = semantic_key[name]["valid"]
    return report


def assess(s, folder, trial, commitment):
    """Grade immutable controller evidence after inference. Keep case details private."""
    from . import formal, verifier
    from .providers import Provider, parse

    packet = parse((folder / "packet.json").read_bytes())
    key = parse((folder / "key.json").read_bytes())
    if digest(encode([packet, key])) != commitment:
        raise ValueError("changed controls or wrong freeze digest")
    manifest = s.read(trial)
    provider = Provider(**manifest["provider"])
    semantic = "checker" in manifest
    if manifest != verifier.plan(packet, provider, commitment, semantic=semantic):
        raise ValueError("trial does not match frozen packet and current reviewer")
    if set(manifest["requests"]) != key.keys():
        raise ValueError("inconsistent key")
    verdicts, checks, evidence = {}, {}, {}
    usage = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "cost_nusd": 0}
    if semantic:
        usage["additional_output_tokens"] = 0
    unresolved = 0
    for case in packet:
        name = case["id"]
        expected = key[name]
        if expected["suite"] != case["suite"] or type(expected["valid"]) is not bool:
            raise ValueError("invalid key")
        row = s.sql(
            "SELECT * FROM model_calls WHERE id=?", (verifier.operation(trial, name),)
        ).fetchone()
        if row and row["result"]:
            if s.read(row["inputs"]) != manifest["requests"][name]:
                raise ValueError("wrong request")
            result = s.read(row["result"])
            verdicts[name] = verifier.verdict(result)
            evidence[name] = row["result"]
            for field in usage.keys() - {"cost_nusd"}:
                usage[field] += result.get("usage", {}).get(field, 0)
            usage["cost_nusd"] += row["cost"] or 0
        if row and row["cost"] is None:
            unresolved += row["bound"]
        if case["suite"] == "formal":
            # Only the operator's frozen controls supply Lean propositions.
            sub = case["submission"]
            try:
                log = formal.verify(sub["lean"], sub["term"])
                checks[name] = {"accepted": True, "log": log}
            except formal.ForbiddenAxiom as exc:
                checks[name] = {"accepted": False, "fault": "axiom", "log": str(exc)}
            except formal.InvalidTerm as exc:
                checks[name] = {"accepted": False, "fault": "term", "log": str(exc)}
            except subprocess.TimeoutExpired:
                if not semantic:
                    raise
                checks[name] = {
                    "accepted": False,
                    "timeout": True,
                    "log": "Lean timed out",
                }
            except ValueError as exc:
                checks[name] = {"accepted": False, "log": str(exc)}
            checks[name]["expected"] = expected["valid"] or expected["reason"] not in (
                "axiom",
                "term",
            )

    if semantic:
        report = grade_combined(key, verdicts, checks)
    else:
        report = grade(key, verdicts)
        report["reviewer_passed"] = report["passed"]
    lean_errors = sum(c["accepted"] != c["expected"] for c in checks.values())
    report.update(
        trial=trial,
        commitment=commitment,
        provider=manifest["provider"],
        destination=manifest["destination"],
        usage=usage,
        reserved_nusd=unresolved,
        lean_disagreements=lean_errors,
        checker=digest(Path(formal.__file__).read_bytes()),
        passed=report["passed"] and not lean_errors and not unresolved,
    )
    for case in packet:
        name = case["id"]
        detail = report["cases"][name]
        detail["submission"] = case["submission"]
        detail["evidence"] = evidence.get(name)
        if name in checks:
            detail["lean_check"] = checks[name]
    summary = dict(report)
    del summary["cases"]
    report_id = digest(encode(report))
    summary["details_digest"] = report_id
    path = folder / f"report-{report_id}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    with s.transaction():
        s.sql(
            "INSERT OR IGNORE INTO verifier_reports VALUES(?,?,?)",
            (report_id, s.clock(), s.put(summary)),
        )
    return summary, path


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("freeze", "grade"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    folder = args.directory
    data = json.loads(args.input.read_text())
    if args.action == "freeze":
        packet, key = freeze(data)
        folder.mkdir(mode=0o700, exist_ok=False)
        (folder / "packet.json").write_bytes(encode(packet))
        (folder / "key.json").write_bytes(encode(key))
        print(digest(encode([packet, key])))
    else:
        key = json.loads((folder / "key.json").read_text())
        packet = json.loads((folder / "packet.json").read_text())
        print(digest(encode([packet, key])))
        result = grade(key, data)
        print(json.dumps(result, indent=2))
        raise SystemExit(0 if result["passed"] else 1)
