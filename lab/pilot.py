import json
import os
import platform
import subprocess
import tempfile
from datetime import UTC, datetime

from . import discovery, formal, history, library, privacy, replay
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


def tool_trial(store):
    """Two new questions for fresh workers. Supply the obstacle, never a tool ID."""
    with store.transaction():
        # A fresh root or a pre-library pilot has no saved repair to retrieve.
        if not library.search(store, name="cover-triples-by-paths"):
            name = "develop-path-cover-v1"
            freeze(
                store,
                name,
                4,
                "Constant paths yield a fixed set of size at most 2h",
                "An uncovered triple in a width-four clause",
            )
            store.enqueue(name, name, "repair", {"obstacle": "paths fixed set"})
        for name, clause in (("single", [1, 2, 3, 4, 5]), ("mixed", [1, -2, 3, 4, 5])):
            target = f"transfer-{name}-v1"
            store.freeze(
                target,
                {
                    "statement": "The constant assignments cover every triple",
                    "scope": f"clause {clause}",
                    "definitions": store.put(MODEL),
                    "prior": "calibration",
                    "assumptions": [],
                    "refutation": "A triple whose outside literals are never all false.",
                },
            )
            store.enqueue(
                target,
                target,
                "transfer",
                {
                    "obstacle": "paths fixed set",
                    "clause": clause,
                },
            )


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
    files = ["worker.py", "sat.py"]
    if "library" in packet and packet["kind"] in ("propose", "repair", "proof"):
        files.append("sat_methods.py")
    proc = run(
        ["/usr/bin/python3", "-E", "-s", "-B", "/worker.py"],
        [(ROOT / f, "/" + f) for f in files],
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
            context = library.context(store, job, spec, data)
            visible = {m["version"] for m in context.get("methods", [])}
            if context:
                packet["library"] = context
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
            # Keep library metadata out of witnesses and independent review packets.
            result = dict(result)
            research = None
            if "tools" in result or "applications" in result:
                research = {
                    "tools": result.pop("tools", []),
                    "applications": result.pop("applications", []),
                    "visible": visible,
                }
            if "unfinished" in result:
                store.save(
                    job,
                    {
                        "gap": result["unfinished"],
                        "next": result["next"],
                        "progress": result.get("progress"),
                    },
                    release=True,
                    research=research,
                )
                return True
            if not store.save(
                job,
                {"saved": store.put(result), "next": "validate output"},
                research=research,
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
            "transfer": "test",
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
    from .research_calls import ledger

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
            "**Offline queue** · "
            + (
                "paused by user" if paused else ", ".join(pending) or "no eligible work"
            ),
            "",
            f"No implication for unrestricted SAT. Simulated cost ${cents / 100:.2f}.",
            f"Model charges ${billing['spent_nusd'] / 1e9:.9f} · reserved ${billing['reserved_nusd'] / 1e9:.9f}.",
            f"Recovered leases · {recoveries}",
            "",
        ]
        campaigns = store.sql(
            """SELECT plan FROM research_steps UNION SELECT plan FROM research_attempts
               UNION SELECT job FROM events WHERE action='research blocked' ORDER BY plan"""
        ).fetchall()
        if campaigns:
            lines[0] = "# Private research log"
            lines += ["## Autonomous research", ""]
            for (plan,) in campaigns:
                steps = store.sql(
                    "SELECT record FROM research_steps WHERE plan=? ORDER BY seq",
                    (plan,),
                ).fetchall()
                attempts = ledger(store, plan)
                last = store.read(steps[-1][0]) if steps else {}
                state = last.get("stop") or "next agent · " + last.get(
                    "next", attempts[-1]["role"] if attempts else "unknown"
                )
                if attempts and attempts[-1]["turn"] > len(steps):
                    state = attempts[-1]["decision"] + " · " + attempts[-1]["role"]
                if not steps and not attempts:
                    state = "no dispatch"
                if paused and not last.get("stop"):
                    state = "paused · " + state
                lines.append(
                    f"- [Plan {plan[:12]}](objects/{plan}) · turns {len(steps)} · calls {len(attempts) or len(steps)} · {state}"
                )
                if last.get("closed_locally"):
                    outcome = (
                        "Final claim refuted by replay."
                        if "witness" in last
                        else "Final universal claim still needs a proof."
                    )
                    lines.append(f"  - Closed locally. {outcome}")
                refusal = store.sql(
                    "SELECT detail FROM events WHERE job=? AND action='research blocked' ORDER BY id DESC LIMIT 1",
                    (plan,),
                ).fetchone()
                if refusal:
                    block = store.read(refusal[0])
                    if "budget" in block:
                        view = block["budget"]
                        lines.append(
                            f"  - Last refusal · {view['binding']} short by {view['shortfall_nusd']} nUSD"
                        )
                    else:
                        lines.append("  - Last refusal · " + block["reason"])
                for item in attempts:
                    cost = item["cost_nusd"]
                    charge = f"{cost} nUSD" if cost is not None else "unresolved"
                    tokens = item.get("usage", {}).get("output_tokens", "?")
                    lines.append(
                        f"  - Turn {item['turn']}.{item['attempt']} · {item['role']} · "
                        f"{item.get('finish_reason', 'unknown')} · output {tokens}/{item['max_tokens']} · "
                        f"{charge} · {item['failure'] or ''} {item['decision']}"
                    )
                for (key,) in steps:
                    step = store.read(key)
                    result = step.get("answer", {})
                    label = result.get("action") or result.get("decision") or ""
                    if "witness" in step:
                        label = f"[checked counterexample](objects/{step['witness']})"
                    elif "proof" in step:
                        label = (
                            f"[Lean {step['lean']['status']}](objects/{step['proof']})"
                        )
                    lines.append(
                        f"  - Round {step['round']} · [{step['role']}](objects/{key}) {label}"
                    )
            lines.append("")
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
            for arg in store.sql("SELECT * FROM arguments WHERE claim=?", (row["id"],)):
                store.read(arg["artifact"])
                deps = json.loads(arg["premises"])
                check = formal.latest(store, arg["artifact"])
                if check:
                    store.read(check["receipt"])
                version = check["verifier"] if check else "legacy"
                status = check["status"] if check else "unversioned"
                receipt = check["receipt"] if check else arg["artifact"]
                requires = f" · requires {', '.join(deps)}" if deps else ""
                lines.append(
                    f"  - [Proof {arg['artifact'][:12]}](objects/{arg['artifact']}) · [{version} · {status}](objects/{receipt}){requires}"
                )
        lines.extend(library.report(store))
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
