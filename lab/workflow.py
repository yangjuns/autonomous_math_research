import json
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from . import history, model_calls
from .isolate import ROOT, run
from .store import digest, encode


def design():
    return (ROOT.parent / "docs" / "DESIGN.md").read_text()


def architecture():
    return digest(
        encode({p.name: digest(p.read_bytes()) for p in sorted(ROOT.glob("*.py"))})
    )


def tick(s, force=False):
    now = s.clock()
    with s.transaction():
        cfg = history.config(s)
        if (
            s.sql("SELECT paused FROM control").fetchone()[0]
            or s.sql("SELECT 1 FROM jobs WHERE state IN ('running','ready')").fetchone()
            or (not force and now < cfg["due"])
            or (cfg["lease"] and cfg["expiry"] > now)
            or history.active_cohort(s, now)
        ):
            return
        token = uuid4().hex
        s.sql("UPDATE workflow SET lease=?,expiry=?", (token, now + 120))
        prior = s.sql("SELECT * FROM evaluations ORDER BY id DESC LIMIT 1").fetchone()
        attempts = [dict(r) for r in s.sql("SELECT * FROM history ORDER BY seq")]
        cutoff = attempts[-1]["seq"] if attempts else 0
        doc = design()
        latest = s.sql(
            "SELECT report FROM verifier_reports ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        snapshot = {
            "verifier": s.read(latest[0]) if latest else None,
            "model_balance": model_calls.balance(s),
            "architecture": architecture(),
            "design": doc,
            "design_hash": digest(doc.encode()),
            "history": attempts,
            "queue": [dict(r) for r in s.sql("SELECT * FROM events")],
            "claims": [dict(r) for r in s.sql("SELECT * FROM claims")],
            "director": [
                s.read(r[0])
                for r in s.sql(
                    "SELECT decision FROM director WHERE decision IS NOT NULL"
                )
            ],
            "baseline": s.read(prior["report"])["metrics"] if prior else None,
            "earlier": [dict(r) for r in s.sql("SELECT * FROM evaluations")],
            "since": cfg["last"],
            "now": now,
            "seconds": now - cfg["last"],
            "version": cfg["version"],
            "previous": prior["cutoff"] if prior else 0,
            "shared": cfg["shared"],
            "changes": [
                {"id": r[0], **s.read(r[0])}
                for r in s.sql(
                    "SELECT revision FROM proposals WHERE applied=?", (cfg["version"],)
                )
            ],
        }
    t = time.monotonic()
    proc = run(
        ["/usr/bin/python3", "-I", "-B", "/evaluate.py"],
        [(ROOT / "evaluator.py", "/evaluate.py")],
        encode(snapshot).decode(),
    )
    if proc.returncode:
        raise RuntimeError(proc.stdout[-500:])
    result = json.loads(proc.stdout)
    result["evaluation"] = {
        "seconds": time.monotonic() - t,
        "cents": 0,
        "pool": "planning_and_writing",
    }
    with s.transaction():
        live = history.config(s)
        if (
            live["lease"] != token
            or live["version"] != cfg["version"]
            or live["expiry"] <= s.clock()
        ):
            return
        if s.sql("SELECT paused FROM control").fetchone()[0]:
            s.sql("UPDATE workflow SET lease=NULL,expiry=NULL")
            return
        if result["proposal"]:
            result["proposal"]["architecture"] = snapshot["architecture"]
            revision = s.put(result["proposal"])
            s.sql(
                "INSERT OR IGNORE INTO proposals VALUES(?,?,'pending',NULL,NULL,NULL)",
                (revision, cfg["version"]),
            )
            result["revision"] = revision
        key = s.put(result)
        s.sql(
            "INSERT INTO evaluations VALUES(NULL,?,?,?,?)",
            (now, cutoff, cfg["version"], key),
        )
        s.sql(
            "UPDATE workflow SET last=?,due=?,lease=NULL,expiry=NULL",
            (now, now + cfg["interval_s"]),
        )
        s.event(None, "workflow evaluation", key)
        return result


def pin_owner(s, public):
    with s.transaction():
        if history.config(s)["owner"]:
            raise ValueError("owner key already pinned")
        proc = subprocess.run(
            ["openssl", "pkey", "-pubin", "-noout", "-text"],
            input=public,
            text=True,
            capture_output=True,
            check=True,
        )
        if "ED25519" not in proc.stdout:
            raise ValueError("requires an Ed25519 public key")
        s.sql("UPDATE workflow SET owner=?", (s.put(public),))


def authorized(s, message, signature):
    owner = history.config(s)["owner"]
    if not owner:
        raise PermissionError("no owner key pinned")
    with tempfile.TemporaryDirectory() as tmp:
        key, body, sig = [Path(tmp) / name for name in ("public", "body", "signature")]
        key.write_text(s.read(owner))
        body.write_bytes(encode(message))
        sig.write_bytes(signature)
        proc = subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-verify",
                "-pubin",
                "-inkey",
                key,
                "-rawin",
                "-in",
                body,
                "-sigfile",
                sig,
            ],
            capture_output=True,
            check=False,
        )
        if proc.returncode:
            raise PermissionError("invalid owner signature")


def decide(s, revision, decision, signature):
    if decision not in ("approve", "reject"):
        raise ValueError("unknown decision")
    with s.transaction():
        cfg = history.config(s)
        row = s.sql("SELECT * FROM proposals WHERE revision=?", (revision,)).fetchone()
        if not row or row["status"] != "pending" or row["base"] != cfg["version"]:
            raise ValueError("stale or unknown proposal")
        proposal = s.read(revision)
        if (
            proposal.get("architecture") != architecture()
            or proposal["design"] != digest(design().encode())
            or proposal["change"] != "share-exact-search"
        ):
            raise ValueError("unsupported or stale revision")
        message = {"decision": decision, "revision": revision, "base": cfg["version"]}
        authorized(s, message, signature)
        applied = None
        if decision == "approve":
            applied = cfg["version"] + 1
            s.sql(
                "UPDATE workflow SET version=?,shared=1,lease=NULL,expiry=NULL",
                (applied,),
            )
            s.sql(
                "UPDATE proposals SET status='stale' WHERE base=? AND status='pending'",
                (cfg["version"],),
            )
        log = s.put({"message": message, "signature": signature.hex()})
        s.sql(
            "UPDATE proposals SET status=?,decision=?,at=?,applied=? WHERE revision=?",
            (decision, log, s.clock(), applied, revision),
        )
        s.event(None, "owner " + decision, log)
