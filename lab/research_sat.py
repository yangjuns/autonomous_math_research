"""Bounded, resumable SAT measurements. Only replay can refute a claim."""

import subprocess

from . import isolate, sat
from .providers import integer, parse
from .store import digest, encode


def policy(enabled):
    return {
        "checker": "sat-replay-v1",
        "reuse": "same-plan measurements, fresh violation replay",
        "generator": "shared-v1" if enabled else None,
        "order": "prior witnesses, previous measurements, hosted challenge, width/positive/negative",
        "slots_per_turn": 144,
        "cpu_seconds_per_slot": 5,
        "wall_seconds_per_slot": 8,
        "memory_bytes": 268435456,
        "structured_max_variables": 13,
        "structured_max_clauses": 4,
        "hosted_challenge_max_variables": 8,
        "hosted_challenge_max_clauses": 12,
    }


def generate(width):
    """One shared signed variable, fresh private variables in every clause."""
    for size in range(3, width + 1):
        for positive in range(1, 4):
            for negative in range(1, 5 - positive):
                if (positive + negative) * (size - 1) > 12:
                    continue
                private = iter(range(2, 14))
                yield [
                    [sign] + [next(private) for _ in range(size - 1)]
                    for sign in [1] * positive + [-1] * negative
                ]


def validate_formula(formula, width, variables, clauses):
    if not isinstance(formula, list) or not 1 <= len(formula) <= clauses:
        raise ValueError("invalid CNF")
    for clause in formula:
        if not isinstance(clause, list) or not 1 <= len(clause) <= width:
            raise ValueError("invalid clause width")
        for literal in clause:
            integer(literal, -variables, variables)
    sat.canonical(formula)


def examples(items, width, records):
    """Resolve references only against this campaign's measured formulas."""
    prior = {m["id"]: m["clauses"] for r in records for m in r.get("measurements", [])}
    if not isinstance(items, list) or not 1 <= len(items) <= 3:
        raise ValueError("expected one to three examples")
    for item in items:
        if isinstance(item, str):
            if item not in prior:
                raise ValueError("unknown measurement")
            yield prior[item], None
            continue
        claimed = None
        if isinstance(item, dict):
            if set(item) != {"clauses", "b", "h"}:
                raise ValueError("expected clauses, b and h")
            claimed = {k: integer(item[k], 0, 13) for k in ("b", "h")}
            item = item["clauses"]
        validate_formula(item, width, 13, 4)
        yield item, claimed


def _worker(policy, clauses, bound):
    files = ("sat.py", "replay.py", "research_sat_worker.py")
    # prlimit inside the existing isolated runner narrows the outer limits.
    proc = isolate.run(
        [
            "/usr/bin/prlimit",
            "--cpu=" + str(policy["cpu_seconds_per_slot"]),
            "--as=" + str(policy["memory_bytes"]),
            "--",
            "/usr/bin/python3",
            "-B",
            "/tmp/research_sat_worker.py",
        ],
        [(isolate.ROOT / f, "/tmp/" + f) for f in files],
        encode([clauses, bound]).decode(),
        timeout=policy["wall_seconds_per_slot"],
        output_limit=2**20,
    )
    if proc.returncode:
        return {"failure": "worker_limit_or_error"}
    return parse(proc.stdout)


def _measure(s, policy, operation, candidate, clauses, bound, replay_check, prior=None):
    # Debit before launch. An interrupted slot remains spent, while completed
    # candidates survive restart with their exact replay result.
    with s.transaction():
        if s.sql("SELECT paused FROM control").fetchone()[0]:
            raise PermissionError("paused")
        previous = s.sql(
            "SELECT result FROM research_checks WHERE operation=? AND candidate=? AND result IS NOT NULL",
            (operation, candidate),
        ).fetchone()
        if previous:
            return s.read(previous[0])
        slot = s.sql(
            "SELECT count(*) FROM research_checks WHERE operation=?", (operation,)
        ).fetchone()[0]
        if slot >= policy["slots_per_turn"]:
            return {"failure": "search_limit"}
        s.sql(
            "INSERT INTO research_checks VALUES(?,?,?,NULL)",
            (operation, slot, candidate),
        )
    # The original small (<=8 variable) replay is bounded by 3**8 assignments.
    # Larger certificates are replayed inside the resource-limited worker.
    small = len(sat.variables(clauses)) <= 8
    try:
        # Only b, h and the tree are independent of the current inequality.
        # Keep expensive replays inside the resource-limited checker.
        if prior and (
            small or not bound or bound[1] * prior["b"] <= bound[0] * prior["h"]
        ):
            result = {"b": prior["b"], "h": prior["h"], "tree": s.read(prior["tree"])}
        else:
            result = _worker(policy, clauses, None if small else bound)
        if small and bound and "failure" not in result:
            replay_check(clauses, result, bound)
    except subprocess.TimeoutExpired:
        result = {"failure": "worker_timeout"}
    except OSError:
        result = {"failure": "worker_unavailable"}
    except ValueError:
        result = {"failure": "checker_disagreement"}
    s.sql(
        "UPDATE research_checks SET result=? WHERE operation=? AND slot=?",
        (s.put(result), operation, slot),
    )
    return result


def _candidates(records, record, width, policy):
    if record["role"] != "challenge":
        if "examples" in record["answer"]:
            for clauses, claimed in examples(
                record["answer"]["examples"], width, records
            ):
                yield clauses, record["role"], claimed
        return
    for r in records:
        if "witness" in r:
            yield r["measurements"][-1]["clauses"], "prior witness", None
    for r in records:
        for item in r.get("measurements", []):
            yield item["clauses"], item["source"], None
    for clauses in record["answer"]["examples"]:
        yield clauses, "challenge", None
    if policy["generator"]:
        for clauses in generate(width):
            yield clauses, policy["generator"], None


def check(s, manifest, records, record, replay_check):
    policy = manifest["evidence"]
    width = manifest["objective"]["width"]
    candidates = {}
    for formula, source, claimed in _candidates(records, record, width, policy):
        clauses = sat.canonical(formula)
        candidates.setdefault(clauses, (source, []))
        if claimed is not None:
            candidates[clauses][1].append(claimed)
    if not candidates:
        return
    bound = None
    if record["role"] == "challenge":
        proposal = records[-1]
        bound = (proposal["answer"]["p"], proposal["answer"]["q"])
    coverage = record["coverage"] = {
        "planned": len(candidates),
        "checked": 0,
        "status": "complete",
    }
    checks = record["measurements"] = []
    # The plan digest pins the controller code and evidence policy. Never
    # reuse results from a continuation prefix or a different cohort arm.
    prior = {
        m["id"]: m
        for r in records
        if r["plan"] == record["plan"] and not r.get("failed")
        for m in r.get("measurements", [])
        if m["checker"] == policy["checker"] and digest(encode(m["clauses"])) == m["id"]
    }
    for clauses, (source, claims) in candidates.items():
        candidate = digest(encode(clauses))
        result = _measure(
            s,
            policy,
            record["operation"],
            candidate,
            clauses,
            bound,
            replay_check,
            prior.get(candidate),
        )
        if "failure" in result:
            coverage.update(status="incomplete", failed_candidate=candidate)
            record.update(
                failed=True,
                failure=result["failure"],
                stop=result["failure"],
                next=None,
            )
            return
        h, b = result["h"], result["b"]
        item = {
            "id": candidate,
            "source": source,
            "clauses": clauses,
            "h": h,
            "b": b,
            "checker": policy["checker"],
            "tree": s.put(result["tree"]),
        }
        if claims:
            item["discrepancies"] = [c for c in claims if c != {"b": b, "h": h}]
        checks.append(item)
        coverage["checked"] += 1
        if bound and bound[1] * b > bound[0] * h:
            if result.get("fixed_through") != bound[0] * h // bound[1]:
                raise RuntimeError("missing replay receipt")
            record["refuted_by"] = candidate
            coverage["status"] = "refuted"
            record["witness"] = s.put(
                {
                    "clauses": clauses,
                    "tree": result["tree"],
                    "height": h,
                    "fixed_through": result["fixed_through"],
                    "claim": proposal["claim"],
                    "candidate": candidate,
                    "checker": policy["checker"],
                }
            )
            return
