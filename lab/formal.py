"""Small trusted submission format. Only a restricted single Lean term is supplied."""

import json
import re
import subprocess
from pathlib import Path

from . import discovery, history, proof_verifier
from .isolate import LEAN, run
from .store import digest

VERSION = "4.19.0"
ALLOWED = {"propext", "Classical.choice", "Quot.sound"}


class ForbiddenAxiom(ValueError):
    """A submitted placeholder or dependency violates the local axiom policy."""


class InvalidTerm(ValueError):
    """Lean rejected the submitted proof term."""


def verify(target, term):
    if re.search(r"\b(sorry|admit|sorryAx|axiom|ofReduceBool|ofReduceNat)\b", term):
        raise ForbiddenAxiom("forbidden axiom or placeholder")
    if not re.fullmatch(r"[A-Za-z0-9_ .(),:=><→λ∀∃∧∨↔+*≤]+", term) or re.search(
        r"\b(unsafe|native_decide|"
        r"theorem|def|instance|example|import|set_option|opaque|macro|run_tac|"
        r"elab|syntax|notation|initialize|where|by|partial|abbrev|open|end)\b",
        term,
    ):
        raise ValueError("unsupported proof term or forbidden declaration")
    # Unused binders are legitimate in proof terms. Keep the axiom output strict.
    source = f"set_option autoImplicit false\nset_option linter.unusedVariables false\nexample : Prop := ({target})\ntheorem result : ({target}) := ({term})\n#print axioms result\n"
    mounts = [(LEAN, "/lean")]
    version = run(["/lean/bin/lean", "--version"], mounts, "")
    if not version.stdout.startswith(f"Lean (version {VERSION},"):
        raise RuntimeError("missing or wrong Lean toolchain")
    proc = run(["/lean/bin/lean", "-j1", "--stdin"], mounts, source)
    log = proc.stdout.strip()
    match = re.fullmatch(r"'result' depends on axioms: \[([^\]]*)\]", log)
    clean = log == "'result' does not depend on any axioms"
    if proc.returncode == 1 and "<stdin>:4:" in log and "error:" in log:
        raise InvalidTerm(log)
    if proc.returncode or not (clean or match):
        raise ValueError(log or "Lean failed")
    if match and not set(re.split(r",\s*", match[1])) <= ALLOWED:
        raise ForbiddenAxiom(log)
    return {
        "source": source,
        "log": log,
        "version": version.stdout.strip(),
        "checker": digest(Path(__file__).read_bytes()),
    }


def latest(store, artifact):
    return store.sql(
        "SELECT * FROM proof_checks WHERE artifact=? ORDER BY seq DESC LIMIT 1",
        (artifact,),
    ).fetchone()


def refresh(store):
    """Compute the least supported set, considering every independent argument."""
    rows = store.sql("SELECT * FROM claims WHERE current").fetchall()
    current = {r["id"] for r in rows if r["verdict"] != "refuted"}
    proofs = {}
    edges = []
    for arg in store.sql("SELECT * FROM arguments WHERE active ORDER BY rowid"):
        store.read(arg["artifact"])
        check = latest(store, arg["artifact"])
        if check:
            store.read(check["receipt"])
            if check["status"] != "accepted":
                raise RuntimeError("active argument lacks an accepted check")
        edges.append(
            (
                arg["claim"],
                set(json.loads(arg["premises"])),
                check["receipt"] if check else arg["artifact"],
            )
        )
    while True:
        size = len(proofs)
        for name, deps, evidence in edges:
            if name in current and deps <= proofs.keys():
                proofs.setdefault(name, evidence)
        if size == len(proofs):
            break
    for row in rows:
        name = row["id"]
        if name in proofs:
            store.sql(
                """UPDATE claims SET verdict='formally proved',
                validation='kernel-checked proof',evidence=? WHERE id=?""",
                (proofs[name], name),
            )
            if row["validation"] == "suspended":
                store.event(None, "support restored", name)
        elif row["verdict"] == "formally proved":
            store.sql(
                """UPDATE claims SET verdict='open',validation='suspended',evidence=NULL
                   WHERE id=?""",
                (name,),
            )
            store.event(None, "support suspended", name)
    discovery.recover(store)


def _acyclic(store, name, premises):
    # Include suspended edges so restoration cannot introduce a cycle.
    graph = {}
    for row in store.sql("SELECT * FROM arguments"):
        graph.setdefault(row["claim"], set()).update(json.loads(row["premises"]))
    todo, seen = list(premises), set()
    while todo:
        dep = todo.pop()
        if dep == name:
            raise ValueError("circular dependency")
        if dep not in seen:
            seen.add(dep)
            todo.extend(graph.get(dep, ()))


def _request(store, data, verifier):
    names = [*data["premises"], data["claim"]]
    specs = [store.claim(n)["spec"] for n in names]
    review = data["review"]
    if (
        not data["author"]
        or not isinstance(review, dict)
        or not review.get("reviewer")
        or data["author"] == review["reviewer"]
        or review.get("approved") is not True
        or review.get("specs") != specs
        or not review.get("meaning")
    ):
        raise ValueError("independent meaning review missing or stale")
    statements = [
        {"id": name, "hash": key, "spec": store.read(key)}
        for name, key in zip(names, specs, strict=True)
    ]
    return {
        "protocol": proof_verifier.PROTOCOL,
        "version": verifier.version,
        "conclusion": statements[-1],
        "premises": statements[:-1],
        "target": " → ".join(f"({item['spec']['lean']})" for item in statements),
        "term": data["term"],
    }


def _check(store, data, inputs, artifact, verifier, previous, action):
    """Run checks outside the write lock. Commit only against the same input revision."""
    name, premises = data["claim"], data["premises"]
    token = history.start(
        store,
        "lean-" + name,
        "lean" if action == "submit" else "reverify",
        inputs,
        actor=data["author"] if action == "submit" else verifier.version,
        target=name,
        direction="formal",
    )
    evidence = {
        "attempt": token,
        "action": action,
        "claim": name,
        "premises": premises,
        "inputs": inputs,
        "artifact": artifact,
        "verifier": verifier.identity,
        "fingerprint": verifier.fingerprint,
        "previous": previous["receipt"] if previous else None,
    }
    if verifier.script is not None:
        evidence["adapter_source"] = store.put(verifier.script.hex())
    status, reason = "accepted", "meaning review and Lean passed"
    request = None
    failure = None
    try:
        request = _request(store, data, verifier)
        evidence["lean"] = verify(request["target"], data["term"])
        review = verifier.review(request)
        evidence["verifier_response"] = review
        if review["decision"] != "accept":
            status = "rejected" if review["decision"] == "reject" else "inconclusive"
            reason = review["reason"]
    except (ForbiddenAxiom, InvalidTerm) as exc:
        status, reason, failure = "rejected", str(exc), exc
    except (RuntimeError, OSError, subprocess.TimeoutExpired, RecursionError) as exc:
        status, reason, failure = "inconclusive", str(exc), exc
    except (ValueError, TypeError, KeyError) as exc:
        status = "inconclusive" if "lean" in evidence else "rejected"
        reason, failure = str(exc), exc

    if request:
        evidence["request"] = store.put(request)
        evidence["target"] = digest(request["target"].encode())
        evidence["review"] = data["review"]
    with store.transaction():
        current = latest(store, artifact)
        stale = None
        if (current and current["seq"]) != (previous and previous["seq"]):
            stale = "newer verification"
        if request:
            for item in [*request["premises"], request["conclusion"]]:
                row = store.sql(
                    "SELECT spec FROM claims WHERE id=? AND current", (item["id"],)
                ).fetchone()
                if not row or row[0] != item["hash"]:
                    stale = "superseded inputs"
        if stale:
            receipt = store.put(
                dict(evidence, at=store.clock(), status="stale", reason=stale)
            )
            history.outcome(store, token, "cancelled", receipt)
            return {
                "claim": name,
                "artifact": artifact,
                "status": "stale",
                "reason": stale,
                "receipt": receipt,
            }
        if status == "accepted":
            try:
                _acyclic(store, name, premises)
            except ValueError as exc:
                status, reason, failure = "rejected", str(exc), exc
        at = store.clock()
        receipt = store.put(dict(evidence, at=at, status=status, reason=reason))
        store.sql(
            """INSERT INTO proof_checks
            (attempt,at,claim,artifact,inputs,verifier,fingerprint,status,receipt)
            VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                token,
                at,
                name,
                artifact,
                inputs,
                verifier.version,
                verifier.fingerprint,
                status,
                receipt,
            ),
        )
        if status == "accepted":
            store.sql(
                "INSERT OR IGNORE INTO arguments VALUES(?,?,?,1)",
                (artifact, name, json.dumps(premises)),
            )
        store.sql(
            "UPDATE arguments SET active=? WHERE artifact=?",
            (status == "accepted", artifact),
        )
        refresh(store)
        validation = "unchecked"
        if status == "accepted":
            validation = "conditional"
            if store.claim(name)["verdict"] == "formally proved":
                validation = (
                    "kernel-checked proof" if action == "submit" else "reverified"
                )
        history.outcome(
            store,
            token,
            "success" if status == "accepted" else status,
            receipt,
            validation,
        )
        store.event(None, action + " " + status, receipt)
    if action == "submit" and failure:
        raise failure
    return {
        "claim": name,
        "artifact": artifact,
        "status": status,
        "receipt": receipt,
        "reason": reason,
    }


def _version(previous, requested):
    if requested is not None:
        return requested
    if previous and previous["verifier"] != "legacy":
        return previous["verifier"]
    return proof_verifier.BUILTIN


def submit(
    store,
    name,
    premises,
    author,
    review,
    term,
    *,
    verifier=None,
    expected_fingerprint=None,
):
    data = {
        "claim": name,
        "premises": premises,
        "author": author,
        "term": term,
        "review": review,
    }
    inputs = store.put(data)
    # Preserve the original argument ID when an older submission is resubmitted.
    row = store.sql(
        "SELECT artifact FROM proof_checks WHERE inputs=? ORDER BY seq DESC LIMIT 1",
        (inputs,),
    ).fetchone()
    artifact = row[0] if row else inputs
    previous = latest(store, artifact)
    requested = proof_verifier.selected_version(store.root, verifier)
    profile = proof_verifier.load(store.root, _version(previous, requested))
    if expected_fingerprint is not None and profile.fingerprint != expected_fingerprint:
        raise PermissionError("verifier changed since plan approval")
    result = _check(store, data, inputs, artifact, profile, previous, "submit")
    if result["status"] != "accepted":
        raise ValueError(result["reason"])
    return result["receipt"]


def supersede(store, name):
    with store.transaction():
        store.claim(name)
        for row in store.sql(
            "SELECT token FROM jobs WHERE claim=? AND state='running'", (name,)
        ):
            history.outcome(store, row[0], "cancelled", store.put("superseded"))
        store.sql("UPDATE claims SET current=0 WHERE id=?", (name,))
        store.sql(
            "UPDATE jobs SET state='stale' WHERE claim=? AND state!='done'", (name,)
        )
        refresh(store)
        store.event(None, "superseded", name)
