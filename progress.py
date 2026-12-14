"""Evaluator-side L3 scoring. Keep the rubric out of agent prompts."""

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path

from lab import formal, replay, research, research_sat
from lab.providers import parse
from lab.store import Store, digest, encode


class Snapshot:
    """Use the controller's content checks without opening a writable Store."""

    read = Store.read

    def __init__(self, root, db):
        self.objects = root / "objects"
        db.row_factory = sqlite3.Row
        self.sql = db.execute
        self.sql("BEGIN")


def freeze(s, cases):
    """Commit evaluator-approved baselines and target roles before dispatch."""
    if not cases or len({c["plan"] for c in cases}) != len(cases):
        raise ValueError("expected a nonempty schedule of distinct plans")
    with s.transaction():
        for case in cases:
            key = case["plan"]
            plan = s.read(key)
            if (
                plan["purpose"] != "autonomous mathematics research v2"
                or plan["prefix"]
                or plan["continue_from"]
                or plan["brief"] is not None
                or s.sql(
                    "SELECT 1 FROM research_attempts WHERE plan=?", (key,)
                ).fetchone()
            ):
                raise ValueError("expected a fresh, unassisted v2 plan")
            if (
                not isinstance(case.get("baseline"), str)
                or not case["baseline"].strip()
            ):
                raise ValueError("document starting evidence and relevance")
            fields = set(case) - {"plan", "baseline"}
            if plan["objective"]["kind"] == "formal":
                if fields != {"on_proof"} or case["on_proof"] not in ("P1", "P2", "P3"):
                    raise ValueError("specify the formal target's role")
            else:
                if fields not in ({"lower"}, {"lower", "refute"}):
                    raise ValueError("expected lower and optional refute")
                if any(not isinstance(case[k], str) for k in fields):
                    raise ValueError("use rational strings for bounds")
                lower = Fraction(case["lower"])
                if lower < 1 or ("refute" in case and Fraction(case["refute"]) < lower):
                    raise ValueError("invalid baseline or already refuted target")
        return s.put(
            {
                "metric": "L3-v1",
                "plans": cases,
                "scorer": digest(Path(__file__).read_bytes()),
            }
        )


def proof(s, plan, record):
    """Count only a committed proof that remains active for this exact target."""
    receipt = s.read(record["proof"])
    claim = s.sql("SELECT * FROM claims WHERE id=?", (receipt["claim"],)).fetchone()
    if not claim or not claim["current"] or claim["verdict"] != "formally proved":
        return None
    spec = s.read(claim["spec"])
    obj = plan["objective"]
    latest = formal.latest(s, receipt["artifact"])
    if (
        not latest
        or latest["status"] != "accepted"
        or not s.sql(
            "SELECT 1 FROM arguments WHERE artifact=? AND claim=? AND active",
            (receipt["artifact"], claim["id"]),
        ).fetchone()
    ):
        return None
    current = s.read(latest["receipt"])
    if (
        receipt["status"] != "accepted"
        or receipt["fingerprint"] != plan["checker"]
        or receipt["claim"] != f"research-{record['plan']}-target"
        or spec["plan"] != record["plan"]
        or spec["lean"] != obj["lean"]
        or spec["statement"] != obj["statement"]
        or spec["assumptions"]
        or not receipt["review"]["approved"]
        or receipt["review"]["reviewer"] != record["operation"]
        or receipt["review"]["specs"] != [claim["spec"]]
        or current["status"] != "accepted"
        or current["claim"] != claim["id"]
        or current["artifact"] != receipt["artifact"]
    ):
        raise ValueError("inconsistent formal evidence")
    return latest["receipt"]


def sat_grade(s, obj, records, case, calibration):
    """Certify lower bounds on the optimal coefficient, never infer an upper bound."""
    if obj["definitions"] != research.MODEL:
        raise ValueError("unrecognized SAT definitions")
    best = Fraction(case.get("lower", 1))
    evidence = None
    for record in records:
        for item in record.get("measurements", []):
            h, b = item["h"], item["b"]
            if any(type(n) is not int or not 0 <= n <= 13 for n in (h, b)):
                raise ValueError("invalid SAT measurement")
            if not h or Fraction(b, h) <= best:
                continue
            clauses = item["clauses"]
            research_sat.validate_formula(clauses, obj["width"], 13, 12)
            if digest(encode(clauses)) != item["id"]:
                raise ValueError("mismatched SAT candidate")
            tree = s.read(item["tree"])
            # Check the tree at height h and exclude every fixed set of size < b.
            replay.check(clauses, tree, h)
            if b - 1 > h:
                replay.check(clauses, tree, b - 1)
            best = Fraction(b, h)
            evidence = {
                "record": digest(encode(record)),
                "candidate": item["id"],
                "source": item["source"],
                "certified_lower": str(best),
            }
    if calibration:
        # Phase E names a starting conjecture, but freezes no prior best bound.
        match = re.match(
            r"Investigate the universal bound (\d*)b ≤ (\d*)h for width",
            obj["question"],
        )
        if not match:
            raise ValueError("unrecognized Phase E objective")
        target = Fraction(int(match[2] or 1), int(match[1] or 1))
        return ("P1", evidence) if best > target else ("P0", None)
    if evidence is None:
        return "P0", None
    if "refute" in case and best > Fraction(case["refute"]):
        return "P3", evidence
    return "P2", evidence


def grade(s, case, calibration, closed):
    key = case["plan"]
    plan = s.read(key)
    obj = plan["objective"]
    records = research._steps(s, key, plan)
    if plan["prefix"] or any(r["plan"] != key for r in records):
        raise ValueError("foreign research records")
    stop = records[-1].get("stop") if records else None
    started = s.sql(
        "SELECT 1 FROM research_attempts WHERE plan=? LIMIT 1", (key,)
    ).fetchone()
    execution = "terminal" if stop else ("unfinished" if started else "unstarted")
    level, evidence = "P0", None
    if obj["kind"] == "sat":
        level, evidence = sat_grade(s, obj, records, case, calibration)
    else:
        for r in records:
            if r.get("lean", {}).get("status") == "accepted":
                receipt = proof(s, plan, r)
                if receipt:
                    level = "P3" if calibration else case["on_proof"]
                    evidence = {"receipt": receipt, "record": digest(encode(r))}
                    break
    return {
        "plan": key,
        "kind": obj["kind"],
        "stop": stop,
        "execution": execution,
        "rubric": {k: v for k, v in case.items() if k != "plan"}
        if not calibration
        else None,
        "level": level if stop or closed else None,
        "evidence": evidence,
    }


def summarize(rows):
    counts = Counter(r["level"] for r in rows)
    total = len(rows)
    execution = Counter(r["execution"] for r in rows)
    result = {
        "scheduled": total,
        "execution": {k: execution[k] for k in ("terminal", "unfinished", "unstarted")},
        "pending": counts[None],
        "grades": {f"P{i}": counts[f"P{i}"] for i in range(4)},
    }
    for threshold, name in enumerate(("L3", "P2+", "L4"), 1):
        n = sum(counts[f"P{i}"] for i in range(threshold, 4))
        result[name] = {
            "count": n,
            "denominator": total,
            "rate": n / total if total and not counts[None] else None,
        }
    return result


def report(s, key, closed=False):
    cohort = s.read(key)
    calibration = cohort.get("metric") != "L3-v1"
    if calibration:
        if "No discovery credit." not in cohort.get("rules", ""):
            raise ValueError("unknown scoring protocol")
    elif cohort["scorer"] != digest(Path(__file__).read_bytes()):
        raise ValueError("scorer changed since freeze")
    rows = [grade(s, c, calibration, closed) for c in cohort["plans"]]
    return {
        "cohort": key,
        "as_of": datetime.now(UTC).isoformat(timespec="seconds"),
        "mode": "calibration only" if calibration else "benchmark",
        "closed_by_evaluator": closed,
        "summary": summarize(rows),
        "by_kind": {
            k: summarize([r for r in rows if r["kind"] == k])
            for k in sorted({r["kind"] for r in rows})
        },
        "cases": rows,
    }


def markdown(data):
    yield f"# Verified research progress · {data['mode']}"
    yield f"\n[Schedule](objects/{data['cohort']}) · {data['as_of']}"
    if data["mode"] == "calibration only":
        yield "\nNo discovery credit. P1 means the named SAT conjecture was refuted. P3 means the fixed Lean target was proved."
    else:
        yield "\nEach campaign contributes its strongest verified result beyond the declared baseline."
    yield "\nP0 = no verified advance · P1 = partial result · P2 = general improvement · P3 = resolution."
    if data["summary"]["pending"]:
        yield "\nInterim snapshot. Counts cover terminal campaigns. Final rates wait for closure."
    if data["closed_by_evaluator"]:
        yield "\nThis cutoff includes unfinished and unstarted campaigns. Any verified result before interruption still counts."
    runs = data["summary"]["execution"]
    yield (
        f"\nOf {data['summary']['scheduled']} scheduled campaigns, "
        f"{runs['terminal']} reached a terminal state, {runs['unfinished']} started without a terminal record "
        f"and {runs['unstarted']} had no reserved attempts."
    )
    yield "\n| Group | Scheduled | Pending | P0 | P1 | P2 | P3 | L3 (P1+) | P2+ | L4 (P3) |"
    yield "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    for label, row in {"All": data["summary"], **data["by_kind"]}.items():
        fields = [label, row["scheduled"], row["pending"], *row["grades"].values()]
        for metric in ("L3", "P2+", "L4"):
            m = row[metric]
            rate = f" ({m['rate']:.1%})" if m["rate"] is not None else " so far"
            fields.append(f"{m['count']}/{m['denominator']}{rate}")
        yield "| " + " | ".join(map(str, fields)) + " |"
    yield "\n| Case | Kind | Grade | Stop | Evidence |"
    yield "|---|---|---|---|---|"
    for i, row in enumerate(data["cases"], 1):
        e = row["evidence"] or {}
        details = (
            f"C ≥ {e['certified_lower']} · {e['source']} · "
            if "certified_lower" in e
            else ""
        )
        ref = e.get("receipt", e.get("record"))
        if ref:
            details += f"[`{ref[:12]}`](objects/{ref})"
        yield (
            f"| [{i:02}](objects/{row['plan']}) | {row['kind']} | "
            f"{row['level'] or 'pending'} | {row['stop'] or row['execution']} | {details or '—'} |"
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("freeze").add_argument("schedule", type=Path)
    view = sub.add_parser("report")
    view.add_argument("cohort")
    view.add_argument(
        "--close", action="store_true", help="include unfinished cases at final cutoff"
    )
    view.add_argument("--markdown", action="store_true")
    args = parser.parse_args()
    if args.action == "freeze":
        store = Store(args.root)
        with closing(store.db):
            print(freeze(store, parse(args.schedule.read_bytes())))
        return
    uri = (args.root / "lab.db").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        data = report(Snapshot(args.root, db), args.cohort, args.close)
    # Operational warnings stay out of archived scores and machine-readable output.
    if (Path.home() / ".config/math-research/backup.json").is_file():
        try:
            import backup

            config = backup.load(backup.CONFIG / "backup.json")
            if args.root.resolve().is_relative_to(Path(config["source"]).resolve()):
                state = backup.Backups(config).status()
                for target in ("local", "cloud"):
                    if state[target]["health"] != "ok":
                        print(
                            f"Warning: {target} backup {state[target]['health']}. Run python3 backup.py status.",
                            file=sys.stderr,
                        )
        except (ImportError, OSError, ValueError, KeyError, TypeError):
            print("Warning: backup status unavailable.", file=sys.stderr)
    print("\n".join(markdown(data)) if args.markdown else json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
