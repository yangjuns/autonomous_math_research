import json
import os
import platform
import subprocess
import tempfile
from datetime import UTC, datetime

from . import discovery, history, privacy, replay
from .isolate import ROOT, run
from .store import encode

MODEL = """Finite CNF with nonzero signed integer literals, distinct variables per clause.
Delete satisfied clauses and falsified literals only. Keep empty clauses. No unit propagation,
component splitting or stopping on contradiction. Qualify iff every clause has width ≤ 2.
b is the minimum number of fixed variables qualifying under every assignment.
h is the minimum worst-case height of a binary variable-query tree with qualifying leaves
and no repeated path query."""
A, B, C = "equality-3-v1", "equality-4-v1", "repair-4-v1"


def freeze(store, name, width, statement, refute):
    store.freeze(
        name,
        {
            "statement": statement,
            "definitions": store.put(MODEL),
            "scope": f"all CNFs of width ≤ {width}",
            "assumptions": [],
            "parent": "calibration only",
            "prior": "unknown",
            "refutation": refute,
        },
    )


def seed(store):
    with store.transaction():
        freeze(store, A, 3, "h = b", "tree of height t with b > t")
        store.enqueue("01-propose", A, "propose", {})


def route(store, job, result, key):
    kind = job["kind"]
    if kind in ("batch", "mine"):
        discovery.advance(store, job, result, key)
    elif kind == "proof":
        store.sql(
            "UPDATE claims SET verdict='candidate proof',evidence=? WHERE id=?",
            (key, job["claim"]),
        )
    elif kind == "propose":
        store.sql(
            """UPDATE claims SET verdict='candidate proof', evidence=?
                     WHERE id=?""",
            (key, A),
        )
        store.enqueue("02-review", A, "review", result)
    elif kind == "review":
        freeze(store, B, 4, "h = b", "tree of height t with b > t")
        store.enqueue("03-search", B, "search", {})
    elif kind == "search":
        privacy.draft(store, B, key)
        store.enqueue("04-replay", B, "replay", result)
    elif kind == "replay":
        store.sql(
            """UPDATE claims SET verdict='refuted',validation='replayed witness',
                     evidence=? WHERE id=?""",
            (key, B),
        )
        privacy.ready(store, B, key)
        freeze(
            store,
            C,
            4,
            "h ≥ 1 implies b ≤ 2h − 1",
            "tree of positive height t with b ≥ 2t",
        )
        store.enqueue("05-repair", C, "repair", result)


def execute(packet):
    proc = run(
        ["/usr/bin/python3", "-E", "-s", "-B", "/worker.py"],
        [(ROOT / f, "/" + f) for f in ("worker.py", "sat.py")],
        encode(packet).decode(),
    )
    if proc.returncode:
        raise ValueError(proc.stdout[-500:])
    return json.loads(proc.stdout)


def step(store, worker=execute):
    job = store.lease()
    if not job:
        return False
    spec = store.read(job["spec"])
    data = store.read(job["input"])
    cp = store.read(job["checkpoint"]) if job["checkpoint"] else {}
    packet = {
        "kind": job["kind"],
        "claim": spec,
        "model": store.read(spec["definitions"]),
        "input": data,
        "checkpoint": cp,
        "change_tactic": job["repeats"] >= 2,
    }
    try:
        if "saved" in cp:
            result = store.read(cp["saved"])
        else:
            if job["kind"] == "batch":
                result = discovery.batch(store, packet, job)
            elif job["kind"] == "mine":
                result = discovery.mine([store.read(k) for k in data["witnesses"]])
            elif job["kind"] == "direct":
                result = discovery.measure(data["clauses"])
            else:
                result = worker(packet)
            if not isinstance(result, dict) or not result:
                raise ValueError("empty output")
            if "unfinished" in result:
                store.save(
                    job,
                    {
                        "gap": result["unfinished"],
                        "next": result["next"],
                        "progress": result.get("progress"),
                    },
                    release=True,
                )
                return True
            if not store.save(
                job, {"saved": store.put(result), "next": "validate output"}
            ):
                return True
        field = {
            "propose": "argument",
            "review": "notes",
            "search": "tree",
            "replay": "tree",
            "repair": "test",
            "batch": "rows",
            "mine": "versions",
            "proof": "argument",
            "direct": "clauses",
        }[job["kind"]]
        if not result.get(field):
            raise ValueError(f"missing {field}")
        if job["kind"] == "replay":
            if (
                job["claim"] != B
                or result != data
                or not isinstance(data["clauses"], list)
                or len(data["clauses"]) != 2
                or max(map(len, data["clauses"])) > 4
            ):
                raise ValueError("witness does not match frozen challenge")
            replay.check(data["clauses"], data["tree"], data["bound"])
            result.pop("fixed", None)  # Replay only certifies h ≤ t < b.
            result.update(
                checker=store.put((ROOT / "replay.py").read_text()),
                environment=platform.python_version(),
                log="Every leaf qualifies. Exhausted all fixed sets through tree bound.",
            )
    except (
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        subprocess.TimeoutExpired,
    ) as exc:
        store.save(
            job,
            {
                "gap": str(exc),
                "status": "timeout"
                if isinstance(exc, subprocess.TimeoutExpired)
                else "rejected"
                if job["kind"] == "replay"
                else "failed",
                "next": "retry with a changed tactic or corrected input",
                "previous": job["checkpoint"],
            },
            release=True,
        )
    else:
        store.finish(job, result, route)
    return True


def report(store):
    from .model_calls import balance

    with store.transaction():
        paused = store.sql("SELECT paused FROM control").fetchone()[0]
        jobs = store.sql("SELECT * FROM jobs ORDER BY created,id").fetchall()
        claims = store.sql(
            "SELECT * FROM claims WHERE current ORDER BY rowid"
        ).fetchall()
        recoveries = store.sql(
            "SELECT count(*) FROM events WHERE action='recovered'"
        ).fetchone()[0]
        pending = [j["id"] for j in jobs if j["state"] in ("ready", "running")]
        cents = store.sql("SELECT coalesce(sum(cents),0) FROM history").fetchone()[0]
        billing = balance(store)
        calls = store.sql("SELECT count(result) FROM model_calls").fetchone()[0]
        lines = [
            "# Private calibration log",
            "",
            f"**What changed** · {sum(j['state'] == 'done' for j in jobs)} queue jobs completed · {calls} model calls recorded.",
            "**Why credible** · Only independent replay or checked Lean terms settle claims. Scripted notes are provisional.",
            "**Next** · "
            + (
                "paused by user" if paused else ", ".join(pending) or "no eligible work"
            ),
            "",
            f"No implication for unrestricted SAT. Simulated cost ${cents / 100:.2f}.",
            f"Model charges ${billing['spent_nusd'] / 1e9:.9f} · reserved ${billing['reserved_nusd'] / 1e9:.9f}.",
            f"Recovered leases · {recoveries}",
            "",
        ]
        latest = store.sql(
            "SELECT report FROM verifier_reports ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        if latest:
            summary = store.read(latest[0])
            state = "passed" if summary["passed"] else "failed"
            lines += [
                "## Independent verifier",
                "",
                f"[{summary['provider']['model']}](objects/{latest[0]}) · {state} · {summary['lean_disagreements']} Lean discrepancies",
            ]
            suites = (
                {
                    "semantic": "AI meaning review",
                    "proofs": "Local proof check",
                    "formal": "Combined",
                }
                if "semantic" in summary
                else {"written": "written", "formal": "formal"}
            )
            for suite, label in suites.items():
                good, bad = summary[suite]["valid"], summary[suite]["flawed"]
                incomplete = sum(
                    group[k]
                    for group in (good, bad)
                    for k in ("missing", "abstain", "timeout")
                )
                lines.append(
                    f"- {label} · false accepts {bad['false_acceptances']}/{bad['total']} · false rejects {good['false_rejections']}/{good['total']} · wrong reasons {bad['wrong_reason']} · incomplete {incomplete}"
                )
            lines.append("")
        lines.append("## Claims")
        for row in claims:
            spec = store.read(row["spec"])
            key = row["evidence"]
            link = f"[evidence](objects/{key})" if key else ""
            if key:
                store.read(key)
            lines.append(
                f"- {row['id']} · {spec['statement']} for {spec['scope']} · {row['verdict']} · {row['validation']} {link}"
            )
            if spec["assumptions"]:
                lines.append(f"  - Assumptions · {spec['assumptions']}")
            for arg in store.sql(
                "SELECT * FROM arguments WHERE claim=? AND active", (row["id"],)
            ):
                store.read(arg["artifact"])
                deps = json.loads(arg["premises"])
                if deps:
                    lines.append(
                        f"  - [Checked implication](objects/{arg['artifact']}) requires {', '.join(deps)}"
                    )
        lines.extend(["", "## Work and objections"])
        for j in jobs:
            key = j["output"] or j["checkpoint"]
            obj = store.read(key) if key else {}
            lines.append(
                f"- {j['id']} · {j['state']} · {j['attempts']} attempts"
                + (f" · [record](objects/{key})" if key else "")
            )
            for field in ("notes", "gap", "test", "next"):
                if field in obj:
                    lines.append(f"  - {obj[field]}")
        lines.extend(["", "## Director and workflow"])
        director = store.sql(
            "SELECT * FROM director WHERE decision IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        cutoff = director["cutoff"] if director else 0
        awaiting = store.sql(
            "SELECT count(*) FROM history WHERE seq>?", (cutoff,)
        ).fetchone()[0]
        lines.append(f"- {awaiting} attempt events await review.")
        if director:
            key = director["decision"]
            decision = store.read(key)
            if "reviewed_history" in decision:
                lines.append(
                    f"- [Attempt events reviewed](objects/{decision['reviewed_history']})"
                )
            lines.append(
                f"- [Director · {decision['action']}](objects/{key}) · {decision['rationale']} {decision['next']}"
            )
        cfg = history.config(store)
        due = datetime.fromtimestamp(cfg["due"], UTC).isoformat()
        lines.append(f"- Workflow v{cfg['version']} · next evaluation {due}")
        previous = store.sql(
            "SELECT report FROM evaluations ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if previous:
            obj = store.read(previous[0])
            lines.append(
                f"- [Evaluation](objects/{previous[0]}) · {obj['finding']} {obj['recommendation']}"
            )
            if obj.get("verifier"):
                lines.append(f"- {obj['gaps']}")
            for effect in obj["effects"]:
                lines.append(
                    f"  - {effect['revision']} · {effect['status']} · savings in cents {effect['saved_cents']}"
                )
        for rev in store.sql("SELECT * FROM proposals"):
            lines.append(
                f"- [Revision](objects/{rev['revision']}) · {rev['status']}"
                + (
                    f" · [decision](objects/{rev['decision']})"
                    if rev["decision"]
                    else " · awaiting owner"
                )
            )
        for packet in store.sql(
            "SELECT p.* FROM packets p JOIN claims c ON c.id=p.claim WHERE c.current"
        ):
            lines.append(
                f"- [Private draft](objects/{packet['draft']}) · "
                + (
                    "ready for private review"
                    if packet["ready"]
                    else "verification pending"
                )
            )
        summary = discovery.summary(store)
        if summary["cases"]:
            key = store.put(summary)
            lines.append(
                f"- [Computation avoided](objects/{key}) · {summary['cases']}/256 direct cases · reuse simulation avoids {summary['avoided_reuse_checked']} solver calls."
            )
        with tempfile.NamedTemporaryFile(mode="w", dir=store.root, delete=False) as f:
            f.write("\n".join(lines) + "\n")
        os.replace(f.name, store.root / "note.md")
