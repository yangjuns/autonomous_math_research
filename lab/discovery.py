"""Bounded calibration experiment. No inference from a finite fit to a universal theorem."""

import json
import tempfile
import time
from collections import Counter
from itertools import combinations
from pathlib import Path

from . import history, replay, sat
from .isolate import ROOT, run
from .store import digest, encode

D = "signs-256-v1"
W = "fit-width4-v1"
MODEL = "cnf-restriction-v1"
TARGET = "width5-b-le-4h"
BATCH = 16


def plan(s, generator=None):
    from .pilot import MODEL as definitions

    spec = {
        "statement": "Measure h and b for four clauses with two shared variables",
        "scope": "256 normalized sign choices",
        "prior": "calibration",
        "definitions": s.put(definitions),
        "assumptions": [],
        "baseline": "direct minimax and triple coverage on each normalized input",
        "decision": "test grouping by multiplicity before reusing it for exploration",
        "domain": "2^20 labeled choices, normalize private signs by exchanging query branches",
        "limits": {
            "cpu_s_per_worker": 30,
            "address_space_bytes": 2**32,
            "candidates": 256,
            "wall_s_per_worker": 30,
            "paid_calls": 0,
            "batch": BATCH,
        },
        "seed": 0,
        "generator": s.put((generator or ROOT / "generator.py").read_text()),
        "checker": s.put((ROOT / "sat.py").read_text()),
        "experiment": digest(Path(__file__).read_bytes()),
    }
    with s.transaction():
        s.freeze(D, spec)
        s.freeze(RULE, RULE_SPEC)
        s.freeze(
            "core-pair-v1",
            {
                "statement": "b = m + v ≤ 4h",
                "scope": "five-clauses with a core pair and three private variables per clause",
                "assumptions": [],
                "prior": "calibration",
                "definitions": spec["definitions"],
            },
        )
        s.enqueue("core-proof", "core-pair-v1", "proof", {"family": "core-pair"})
        s.enqueue("signs-000", D, "batch", {"start": 0, "stop": BATCH})


def normalize(f):
    counts = Counter(abs(x) for c in f for x in c)
    return [[abs(x) if counts[abs(x)] == 1 else x for x in c] for c in f]


def lift(tree, flipped):
    if tree is None:
        return None
    x, left, right = tree
    if x in flipped:
        left, right = right, left
    return [x, lift(left, flipped), lift(right, flipped)]


def costs(f):
    return sat.adaptive(f)[0], len(sat.coverage(f))


def compare_reduction(f, reduce=normalize):
    if costs(f) != costs(reduce(f)):
        raise ValueError("reduction changes the measured costs")


def validate(formulas, start, stop):
    if (
        not 0 <= start < stop <= 256
        or stop - start > BATCH
        or len(formulas) != stop - start
    ):
        raise ValueError("batch bounds")
    seen = set()
    for f in formulas:
        if not isinstance(f, list) or not all(isinstance(c, list) for c in f):
            raise ValueError("invalid formula type")
        sat.canonical(f)
        if len(f) != 4 or any(
            list(map(abs, c[:2])) != [1, 2]
            or c[2:] != list(range(3 + 3 * i, 6 + 3 * i))
            for i, c in enumerate(f)
        ):
            raise ValueError("outside sign domain")
        seen.add(
            sum(1 << (2 * i + j) for i, c in enumerate(f) for j in (0, 1) if c[j] < 0)
        )
    if seen != set(range(start, stop)):
        raise ValueError("duplicate or missing sign choice")


def group(f):
    return "+".join(
        map(str, sorted(Counter(tuple(c[:2]) for c in f).values(), reverse=True))
    )


def measure(f):
    h, tree = sat.adaptive(f)
    chosen = sat.coverage(f)
    sets = [set(map(abs, c)) for c in f]
    return {
        "clauses": f,
        "width": max(map(len, f)),
        "count": len(f),
        "occurrences": dict(Counter(x for c in sets for x in c)),
        "intersections": [len(a & b) for a, b in combinations(sets, 2)],
        "h": h,
        "b": len(chosen),
        "tree": tree,
        "fixed": chosen,
        "kind": "exact finite",
    }


def timed(fn):
    t, c = time.monotonic(), time.process_time()
    value = fn()
    return value, {
        "elapsed_s": time.monotonic() - t,
        "cpu_s": time.process_time() - c,
        "calls": 0,
        "cents": 0,
    }


def score(formulas):
    rows, baseline = timed(lambda: [measure(f) for f in formulas])

    def reduced(cache):
        values = []
        for f in formulas:
            k = group(f)
            if k not in cache:
                cache[k] = costs(f)
            values.append(cache[k])
        return values

    cache = {}
    predictions, first = timed(lambda: reduced(cache))

    def build_index():
        return {digest(encode(r["clauses"])): (digest(encode(r)), r) for r in rows}

    index, maintenance = timed(build_index)

    def cached():
        values = []
        for f in formulas:
            key, r = index[digest(encode(f))]
            if key != digest(encode(r)) or r["clauses"] != f:
                raise ValueError("stale cached certificate")
            values.append((r["h"], r["b"]))
        return values

    repeat, reuse = timed(cached)
    for metric in ("elapsed_s", "cpu_s"):
        first[metric] += maintenance[metric]
    if predictions != repeat or predictions != [(r["h"], r["b"]) for r in rows]:
        raise ValueError("shortcut disagrees with direct search")
    baseline["checked"] = len(rows)
    first["checked"] = len(cache)
    reuse["checked"] = 0
    return {"rows": rows, "baseline": baseline, "first": first, "reuse": reuse}


def component(s, job, tactic, inputs, work):
    token = history.start(
        s,
        job["id"],
        tactic,
        s.put(inputs),
        parent=job["token"],
        target=job["spec"],
        actor="local computation",
    )
    try:
        result = work()
    except Exception as exc:
        history.outcome(s, token, "failed", s.put(str(exc)))
        raise
    history.outcome(
        s,
        token,
        "success",
        s.put(result),
        "finite search" if tactic == "score" else "unchecked",
    )
    return result


def batch(s, packet, job):
    p = packet["input"]
    spec = packet["claim"]
    if digest(Path(__file__).read_bytes()) != spec["experiment"] or (
        ROOT / "sat.py"
    ).read_text() != s.read(spec["checker"]):
        raise ValueError("pinned experiment changed")

    # Measure inside the PID namespace. Outer rusage may only account for bwrap.
    wrapper = [
        "/usr/bin/python3",
        "-I",
        "-c",
        r"""
import resource, subprocess, sys
proc=subprocess.run(sys.argv[1:],check=False)
usage=resource.getrusage(resource.RUSAGE_CHILDREN)
print("\n",usage.ru_utime+usage.ru_stime)
sys.exit(proc.returncode)
""",
    ]
    cpu = {}

    def decode(proc, role):
        payload, used = proc.stdout.rstrip().rsplit("\n", 1)
        cpu[role] = float(used)
        return json.loads(payload)

    start = time.monotonic()
    begin = time.process_time()

    def generate():
        with tempfile.NamedTemporaryFile(mode="w") as script:
            script.write(s.read(spec["generator"]))
            script.flush()
            proc = run(
                wrapper + ["/usr/bin/python3", "-I", "-B", "/generator.py"],
                [(script.name, "/generator.py")],
                encode(p).decode(),
                output_limit=32768,
            )
        if proc.returncode or len(proc.stdout) > 32768:
            raise ValueError("generator failed or exceeded output limit")
        formulas = decode(proc, "generator")
        validate(formulas, **p)
        return formulas

    formulas = component(s, job, "generate", p, generate)

    def check():
        result = run(
            wrapper
            + [
                "/usr/bin/python3",
                "-E",
                "-s",
                "-B",
                "-c",
                "import sys; sys.path.insert(0,'/');from lab.score import main;main()",
            ],
            [
                (ROOT / f, "/lab/" + f)
                for f in (
                    "__init__.py",
                    "score.py",
                    "sat.py",
                    "discovery.py",
                    "replay.py",
                    "store.py",
                    "history.py",
                    "isolate.py",
                )
            ],
            encode(formulas).decode(),
        )
        if result.returncode:
            raise ValueError(result.stdout[-500:])
        obj = decode(result, "scorer")
        validate([r["clauses"] for r in obj["rows"]], **p)
        return obj

    obj = component(s, job, "score", formulas, check)
    cpu["controller"] = time.process_time() - begin
    obj.update(
        cursor=p["stop"],
        wall_s=time.monotonic() - start,
        total_cpu_s=sum(cpu.values()),
        cpu=cpu,
    )
    return obj


def summary(s):
    batches = [
        s.read(r[0])
        for r in s.sql(
            "SELECT output FROM jobs WHERE kind='batch' AND state='done' ORDER BY id"
        )
    ]
    rows = [r for batch in batches for r in batch["rows"]]
    table = {}
    for r in rows:
        k = group(r["clauses"])
        record = table.setdefault(k, {"count": 0, "h": r["h"], "b": r["b"]})
        if (r["h"], r["b"]) != (record["h"], record["b"]):
            raise ValueError("grouping fails")
        record["count"] += 1
    totals = {
        key: {
            metric: sum(b[key][metric] for b in batches)
            for metric in ("elapsed_s", "cpu_s", "checked", "calls", "cents")
        }
        for key in ("baseline", "first", "reuse")
    }
    validated = {k: v + totals["first"][k] for k, v in totals["baseline"].items()}
    totals["first_validated"] = validated
    avoided = {
        phase: {k: totals["baseline"][k] - totals[phase][k] for k in validated}
        for phase in ("first_validated", "reuse")
    }
    return {
        "table": table,
        "cases": len(rows),
        "cost": totals,
        "computation_avoided": avoided,
        "total_cpu_s": sum(b.get("total_cpu_s", 0) for b in batches),
        "projected_unrun_sign_variants": len(rows) * 4095,
        "distinct_direct_inputs": len({encode(r["clauses"]) for r in rows}),
        "wall_s": sum(b["wall_s"] for b in batches),
        "avoided_first_checked": len(rows)
        - totals["first"]["checked"]
        - totals["baseline"]["checked"],
        "avoided_reuse_checked": len(rows) - totals["reuse"]["checked"],
        "scope": "First validated includes direct checks, representatives and indexing. Reuse times exact certificate lookup. Combined CPU includes generator, scorer and controller work, excluding sandbox launchers. Wall time includes sandbox startup. No exhaustive claim for unnormalized signs.",
    }


def member(f):
    sat.canonical(f)
    n = Counter(abs(x) for c in f for x in c)
    return bool(f) and all(
        len(c) == 5 and sum(n[abs(x)] == 1 for x in c) >= 3 for c in f
    )


def fit(rows):
    if not rows or any(r["h"] < 1 or r["kind"] != "exact finite" for r in rows):
        raise ValueError("requires nonvacuous exact data")
    return next(
        (a for a in range(1, 5) if all(r["b"] <= 1 + a * (r["h"] - 1) for r in rows)),
        None,
    )


def mine(witnesses):
    training = [measure([[1, 2, 3]]), measure([[1, 2, 3], [4, 5, 6]])]
    candidates = [fit(training)]
    constraints = []
    for w in witnesses:
        replay.check(w["clauses"], w["tree"], w["bound"])
        r = measure(w["clauses"])
        if r["width"] > 4 or r["h"] < 1:
            raise ValueError("wrong witness scope")
        constraints.append(r)
        a = fit(training + constraints)
        if a != candidates[-1]:
            candidates.append(a)
    held = [
        measure(f)
        for f in (
            [[1, 2, 3, 4]],
            [[1, 2, 3, 4], [5, 6, 7, 8]],
            [[1, 2, 3, 4], [-1, 2, 5, 6]],
        )
    ]
    a = fit(training + constraints + held)
    if a != candidates[-1]:
        candidates.append(a)
    return {
        "language": "b ≤ 1 + a(h − 1), 1 ≤ a ≤ 4, minimize a",
        "versions": candidates,
        "training": training,
        "constraints": constraints,
        "held_out": held,
        "excluded": [],
        "survivor": a,
    }


def advance(s, job, result, key):
    if job["kind"] == "batch":
        cursor = result["cursor"]
        if cursor < 256:
            s.enqueue(
                f"signs-{cursor:03}",
                D,
                "batch",
                {"start": cursor, "stop": cursor + BATCH},
            )
        else:
            records = [
                r[0]
                for r in s.sql(
                    "SELECT output FROM jobs WHERE kind='batch' AND state='done' ORDER BY id"
                )
            ] + [key]
            if len(records) != 256 // BATCH:
                raise ValueError("incomplete coverage")
            manifest = s.put({"normalized_cases": 256, "batches": records})
            s.sql(
                "UPDATE claims SET validation='finite search (256 normalized cases)', evidence=? WHERE id=?",
                (manifest, D),
            )
            s.event(job["id"], "finite coverage", manifest)
        return
    if job["kind"] == "mine":
        s.sql(
            "UPDATE claims SET validation='finite search (slopes 1 through 4)', evidence=? WHERE id=?",
            (key, W),
        )
        parent = None
        for a in result["versions"]:
            if a is None:
                s.event(job["id"], "template exhausted", key)
                return
            name = f"width4-slope-{a}-v1"
            s.freeze(
                name,
                {
                    "statement": f"h ≥ 1 implies b ≤ 1 + {a}(h − 1)",
                    "scope": "width ≤ 4",
                    "definitions": s.read(job["spec"])["definitions"],
                    "prior": "calibration",
                    "assumptions": [],
                    "predecessor": parent,
                    "fit": key,
                },
            )
            if a == 1 and result["constraints"]:
                w = result["constraints"][0]
                if w["b"] > w["h"]:
                    s.sql(
                        "UPDATE claims SET verdict='refuted',validation='replayed witness',evidence=? WHERE id=?",
                        (s.read(job["input"])["witnesses"][0], name),
                    )
            parent = name
        s.enqueue("prove-" + parent, parent, "proof", {"slope": a, "fit": key})


RULE = "conditional-width5-v1"
RULE_SPEC = {
    "statement": "For natural costs b and h, b ≤ 12 and 3 ≤ h imply b ≤ 4h",
    "lean": "∀ b h : Nat, b ≤ 12 → 3 ≤ h → b ≤ 4 * h",
    "scope": "arithmetic implication only",
    "assumptions": ["b ≤ 12", "3 ≤ h"],
    "definitions": MODEL,
    "prior": "calibration",
    "target": TARGET,
}


def can_skip(s, f, target, model, rule=RULE):
    """Only use the arithmetic implication after exact, finite checks of its hypotheses."""
    if target != TARGET or model != MODEL or not member(f):
        return False
    claim = s.sql("SELECT * FROM claims WHERE current AND id=?", (rule,)).fetchone()
    if (
        not claim
        or claim["verdict"] != "formally proved"
        or s.read(claim["spec"]) != RULE_SPEC
    ):
        return False
    s.read(claim["evidence"])
    # A fixed set is an upper certificate. Check it directly on all assignments.
    from itertools import product

    chosen = sat.coverage(f)
    if len(chosen) > 12:
        return False
    for bits in product((False, True), repeat=len(chosen)):
        residual = sat.canonical(f)
        for x, bit in zip(chosen, bits):
            residual = sat.restrict(residual, x if bit else -x)
        if not sat.qualifies(residual):
            return False

    # Rule out every tree of height at most two on this concrete input.
    def possible(residual, d):
        if sat.qualifies(residual):
            return True
        return d > 0 and any(
            all(possible(sat.restrict(residual, v), d - 1) for v in (x, -x))
            for x in sat.variables(residual)
        )

    return not possible(sat.canonical(f), 2)


def cover(s, cases, target=TARGET, model=MODEL):
    with s.transaction():
        for f in cases:
            item = s.put({"target": target, "model": model, "clauses": f})
            if can_skip(s, f, target, model):
                s.sql(
                    "INSERT OR IGNORE INTO exclusions VALUES(?,?,?)",
                    (item, RULE, s.claim(RULE)["evidence"]),
                )
            else:
                s.enqueue("direct-" + item, D, "direct", {"clauses": f})


def recover(s):
    for item, rule, proof in s.sql("SELECT * FROM exclusions").fetchall():
        data = s.read(item)
        if not can_skip(s, data["clauses"], data["target"], data["model"], rule):
            s.sql("DELETE FROM exclusions WHERE item=?", (item,))
            s.enqueue("direct-" + item, D, "direct", {"clauses": data["clauses"]})
            s.event("direct-" + item, "reopened coverage", proof)
        elif proof != s.claim(rule)["evidence"]:
            s.sql(
                "UPDATE exclusions SET proof=? WHERE item=?",
                (s.claim(rule)["evidence"], item),
            )


def prepare_fit(s):
    from .pilot import B

    with s.transaction():
        claim = s.claim(B)
        witnesses = [
            r[0]
            for r in s.sql(
                "SELECT DISTINCT output FROM jobs WHERE kind='replay' AND claim=? AND state='done' ORDER BY output",
                (B,),
            )
        ]
        if claim["validation"] != "replayed witness" or not witnesses:
            raise ValueError("complete the width-four replay first")
        s.freeze(
            W,
            {
                "statement": "Fit b ≤ 1 + a(h − 1), minimize integer a in 1..4",
                "scope": "width ≤ 4 and h ≥ 1",
                "definitions": s.read(claim["spec"])["definitions"],
                "prior": "calibration",
                "assumptions": [],
            },
        )
        s.enqueue("fit-width4", W, "mine", {"witnesses": witnesses})
