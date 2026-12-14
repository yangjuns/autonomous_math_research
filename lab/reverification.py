"""Selection, inspection and replay of formal arguments. No research job is rerun."""

import json

from . import formal, proof_verifier
from .store import digest


def records(store, claim=None):
    if (
        claim is not None
        and not store.sql("SELECT 1 FROM claims WHERE id=?", (claim,)).fetchone()
    ):
        raise ValueError("unknown claim")
    rows = store.sql(
        "SELECT * FROM proof_checks WHERE (? IS NULL OR claim=?) ORDER BY seq",
        (claim, claim),
    )
    results = []
    for row in rows:
        receipt = store.read(row["receipt"])
        results.append(
            {
                **dict(row),
                "reason": receipt.get("reason"),
                "latest": formal.latest(store, row["artifact"])["seq"] == row["seq"],
            }
        )
    return results


def _inputs(store, row, previous):
    """Load exact submitted bytes. Some pre-history roots have only the Lean source."""
    artifact = row["artifact"]
    original = store.read(artifact)
    if previous:
        receipt = store.read(previous["receipt"])
        inputs = previous["inputs"]
        data = store.read(inputs)
        if previous["verifier"] != "legacy" and (
            receipt["artifact"] != artifact
            or receipt["inputs"] != inputs
            or receipt["status"] != previous["status"]
        ):
            raise RuntimeError("verification record mismatch")
    else:
        if "source" not in original:
            raise RuntimeError("missing verification record")
        names = [*original["premises"], original["claim"]]
        target = " → ".join(
            f"({store.read(store.claim(n)['spec'])['lean']})" for n in names
        )
        prefix = f"theorem result : ({target}) := ("
        lines = [
            line for line in original["source"].splitlines() if line.startswith(prefix)
        ]
        if (
            len(lines) != 1
            or not lines[0].endswith(")")
            or original["target"] != digest(target.encode())
        ):
            raise RuntimeError("cannot recover exact legacy term")
        data = {k: original[k] for k in ("claim", "premises", "author", "review")}
        data["term"] = lines[0][len(prefix) : -1]
        inputs = store.put(data)
    if data["claim"] != row["claim"] or data["premises"] != json.loads(row["premises"]):
        raise RuntimeError("argument metadata mismatch")
    return inputs, data


def _selection(store, claim, proof, from_verifier):
    current = {r[0] for r in store.sql("SELECT id FROM claims WHERE current")}
    if claim and claim not in current:
        raise ValueError("unknown or superseded claim")
    rows = []
    for row in store.sql("SELECT * FROM arguments ORDER BY rowid"):
        deps = set(json.loads(row["premises"]))
        if row["claim"] in current and deps <= current:
            rows.append((row, deps, formal.latest(store, row["artifact"])))
    if not (claim or proof or from_verifier):
        return rows
    # Traverse edges rather than rechecking unrelated alternatives of the same claim.
    affected = {claim} if claim else set()
    chosen = set()
    for row, _, prior in rows:
        if (
            row["claim"] == claim
            or row["artifact"] == proof
            or (prior["verifier"] if prior else "legacy") == from_verifier
        ):
            chosen.add(row["artifact"])
            affected.add(row["claim"])
    if not chosen and not claim:
        raise ValueError("no current arguments match the selector")
    while True:
        size = len(chosen)
        for row, deps, _ in rows:
            if deps & affected:
                chosen.add(row["artifact"])
                affected.add(row["claim"])
        if size == len(chosen):
            return [entry for entry in rows if entry[0]["artifact"] in chosen]


def reverify(
    store,
    *,
    all_proofs=False,
    verifier=None,
    claim=None,
    proof=None,
    from_verifier=None,
    dry_run=False,
):
    explicit = [v for v in (claim, proof, from_verifier) if v is not None]
    if len(explicit) > 1 or (all_proofs and explicit) or "" in explicit:
        raise ValueError("use a single selector with --affected-only")
    profiles = {}
    verifier = proof_verifier.selected_version(store.root, verifier)
    if verifier is not None:
        profiles[verifier] = proof_verifier.load(store.root, verifier)
    with store.transaction():
        rows = _selection(store, claim, proof, from_verifier)
    plan = []
    for row, _, previous in rows:
        version = formal._version(previous, verifier)
        if version not in profiles:
            profiles[version] = proof_verifier.load(store.root, version)
        profile = profiles[version]
        if (
            not all_proofs
            and not explicit
            and row["active"]
            and previous
            and previous["status"] == "accepted"
            and previous["fingerprint"] == profile.fingerprint
        ):
            continue
        plan.append((row, previous, profile))

    results = []
    for row, previous, profile in plan:
        item = {
            "claim": row["claim"],
            "artifact": row["artifact"],
            "from": previous["verifier"] if previous else "legacy",
            "verifier": profile.version,
            "fingerprint": profile.fingerprint,
        }
        if not dry_run:
            if store.sql("SELECT paused FROM control").fetchone()[0]:
                raise PermissionError("paused")
            inputs, data = _inputs(store, row, previous)
            item.update(
                formal._check(
                    store, data, inputs, row["artifact"], profile, previous, "reverify"
                )
            )
        results.append(item)
    if not dry_run:
        # A premise may have been replayed after a conditional argument.
        for item in results:
            item["validation"] = store.sql(
                "SELECT validation FROM claims WHERE id=?", (item["claim"],)
            ).fetchone()[0]
    suspended = [
        row[0]
        for row in store.sql(
            "SELECT id FROM claims WHERE current AND validation='suspended' ORDER BY id"
        )
    ]
    return {
        "dry_run": dry_run,
        "selected": len(plan),
        "results": results,
        "suspended": suspended,
        "failed": sum(r.get("status") not in (None, "accepted") for r in results),
    }
