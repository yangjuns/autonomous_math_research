import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import discovery, formal, history, pilot, proof_verifier
from lab.generator import generate
from lab.reverification import records, reverify
from lab.store import Store, digest

# Runs under the same sandbox as an installed external verifier.
ADAPTER = """
import hashlib, json, os, sys
raw = sys.stdin.buffer.read()
req = json.loads(raw)
assert 'LAB_SECRET' not in os.environ
assert 'review' not in req
assert not os.path.exists(ROOT)
assert 'term' in req and 'spec' in req['conclusion']
decision = 'reject' if req['conclusion']['id'] == REJECT else 'accept'
print(json.dumps({'protocol':req['protocol'], 'version':req['version'],
    'request_hash':hashlib.sha256(raw).hexdigest(), 'decision':decision, 'reason':'test decision'}))
"""


class Replay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "verifiers").mkdir()
        self.restart()

    def restart(self):
        self.s = Store(self.root)
        self.addCleanup(self.s.db.close)

    def install(self, name="v2.0", reject=None):
        script = self.root / "verifiers" / (name + ".py")
        script.write_text(
            ADAPTER.replace("ROOT", repr(str(self.root))).replace(
                "REJECT", repr(reject)
            )
        )
        return script

    def inputs(self, name, premises=(), term=None):
        with self.s.transaction():
            self.s.freeze(
                name,
                {"statement": name, "lean": "True", "scope": "test", "assumptions": []},
            )
        review = {
            "reviewer": "reader",
            "approved": True,
            "meaning": "True is intended",
            "specs": [self.s.claim(k)["spec"] for k in [*premises, name]],
        }
        return {
            "name": name,
            "author": "author",
            "premises": list(premises),
            "review": review,
            "term": term or ("fun h => h" if premises else "True.intro"),
        }

    def submit(self, *args, **kw):
        return formal.submit(self.s, **self.inputs(*args, **kw))

    def test_transitive_suspension_restoration_and_alternative(self):
        self.submit("a")
        self.submit("b", ["a"])
        self.submit("c", ["b"])
        self.submit("d", ["b"])
        independent = self.submit("d")
        unrelated = self.submit("e")
        self.install(reject="a")
        with patch.dict(os.environ, LAB_SECRET="private"):
            result = reverify(self.s, claim="a", verifier="v2.0")
        self.assertEqual(result["selected"], 4)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["suspended"], ["a", "b", "c"])
        for name in "abc":
            self.assertIsNone(self.s.claim(name)["evidence"])
            self.assertEqual(self.s.claim(name)["verdict"], "open")
        self.assertEqual(self.s.claim("d")["evidence"], independent)
        self.assertEqual(self.s.claim("e")["evidence"], unrelated)
        self.restart()
        self.assertEqual(reverify(self.s, dry_run=True)["selected"], 1)
        self.install("v3")
        self.assertEqual(
            reverify(self.s, from_verifier="v2.0", verifier="v3")["suspended"], []
        )
        for name in "abcde":
            self.assertEqual(self.s.claim(name)["verdict"], "formally proved")
        checks = records(self.s, "a")
        self.assertEqual(
            [r["status"] for r in checks], ["accepted", "rejected", "accepted"]
        )
        self.assertEqual(len({r["inputs"] for r in checks}), 1)
        self.assertEqual(
            self.s.read(checks[2]["receipt"])["previous"], checks[1]["receipt"]
        )
        self.assertEqual(len(records(self.s, "e")), 1)

    def test_changed_source_and_inconclusive(self):
        script = self.install()
        key = formal.submit(self.s, **self.inputs("a"), verifier="v2.0")
        receipt = self.s.read(key)
        self.assertEqual(receipt["verifier"]["adapter"], digest(script.read_bytes()))
        self.assertEqual(self.s.read(receipt["request"])["target"], "(True)")
        self.assertIn("version", receipt["lean"])
        self.assertEqual(reverify(self.s)["selected"], 0)
        script.write_text("print('{}')")
        plan = reverify(self.s, dry_run=True)
        self.assertEqual(plan["selected"], 1)
        self.assertEqual(len(records(self.s)), 1)
        result = reverify(self.s)
        self.assertEqual(result["results"][0]["status"], "inconclusive")
        self.assertEqual(result["suspended"], ["a"])
        with patch.object(
            formal, "verify", side_effect=subprocess.TimeoutExpired("lean", 30)
        ):
            self.assertEqual(reverify(self.s, verifier="builtin-v1")["failed"], 1)
        self.assertEqual(reverify(self.s)["suspended"], [])
        with self.assertRaises(ValueError):
            reverify(self.s, verifier="../v2.0")
        with self.assertRaises(ValueError):
            reverify(self.s, verifier="unknown")

    def test_conditional_and_superseded(self):
        self.inputs("a")
        self.submit("b", ["a"])
        self.assertEqual(reverify(self.s, all_proofs=True)["selected"], 1)
        self.assertEqual(self.s.claim("b")["verdict"], "open")
        self.submit("a")
        formal.supersede(self.s, "a")
        self.assertEqual(reverify(self.s, all_proofs=True)["selected"], 0)
        self.assertEqual(self.s.claim("b")["validation"], "suspended")
        self.assertIsNone(self.s.claim("b")["evidence"])
        self.assertEqual(len(records(self.s, "a")), 1)

    def test_installed_default_and_response_binding(self):
        self.submit("a")
        script = self.install()
        (self.root / "verifiers/default").write_text("v2.0\n")
        key = self.submit("b")
        self.assertEqual(self.s.read(key)["verifier"]["version"], "v2.0")
        self.assertEqual(reverify(self.s)["selected"], 1)
        self.assertEqual(reverify(self.s)["selected"], 0)
        script.write_text(
            script.read_text().replace(
                "hashlib.sha256(raw)", "hashlib.sha256(b'other')"
            )
        )
        result = reverify(self.s)
        self.assertEqual(result["failed"], 2)
        self.assertEqual(result["suspended"], ["a", "b"])
        self.assertEqual(reverify(self.s, verifier="builtin-v1")["suspended"], [])

    def test_older_attempt_cannot_overwrite_newer_failure(self):
        self.submit("a")
        self.install(reject="a")
        original = proof_verifier.Verifier.review
        other = Store(self.root)
        self.addCleanup(other.db.close)

        def interleave(profile, request):
            if profile.version == "builtin-v1":
                reverify(other, verifier="v2.0")
            return original(profile, request)

        with patch.object(proof_verifier.Verifier, "review", interleave):
            result = reverify(self.s, all_proofs=True)
        self.assertEqual(result["results"][0]["status"], "stale")
        self.assertEqual(self.s.claim("a")["validation"], "suspended")
        self.assertEqual(records(self.s)[-1]["verifier"], "v2.0")

    def test_failure_does_not_disable_an_independent_proof(self):
        self.submit("a")
        second = self.submit("a", term="(True.intro)")
        first = records(self.s)[0]["artifact"]
        self.install(reject="a")
        self.assertEqual(reverify(self.s, proof=first, verifier="v2.0")["failed"], 1)
        self.assertEqual(self.s.claim("a")["evidence"], second)
        self.assertEqual(self.s.claim("a")["verdict"], "formally proved")
        self.assertEqual(len(records(self.s, "a")), 3)
        self.assertEqual(reverify(self.s, all_proofs=True, dry_run=True)["selected"], 2)

    def test_adapter_cannot_bypass_lean_or_review(self):
        self.install()
        with self.assertRaises(ValueError):
            formal.submit(self.s, **self.inputs("a", term="sorry"), verifier="v2.0")
        data = self.inputs("a")
        data["review"]["approved"] = False
        with self.assertRaises(ValueError):
            formal.submit(self.s, **data, verifier="v2.0")
        self.assertEqual(
            [r["status"] for r in records(self.s)], ["rejected", "rejected"]
        )
        self.assertEqual(reverify(self.s, all_proofs=True)["selected"], 0)
        self.assertEqual(self.s.claim("a")["verdict"], "open")

    def test_legacy_upgrade(self):
        for name in ["with-history", "source-only"]:
            data = self.inputs(name)
            data["claim"] = data.pop("name")
            inputs = self.s.put(data)
            target = "(True)"
            old = self.s.put(
                {
                    "target": digest(target.encode()),
                    "premises": [],
                    "author": "author",
                    "review": data["review"],
                    "claim": name,
                    **formal.verify(target, "True.intro"),
                }
            )
            self.s.sql("INSERT INTO arguments VALUES(?,?,?,1)", (old, name, "[]"))
            if name == "with-history":
                token = history.start(self.s, "lean-" + name, "lean", inputs)
                history.outcome(self.s, token, "success", old, "kernel-checked proof")
        self.restart()
        self.assertEqual(records(self.s)[0]["verifier"], "legacy")
        self.assertEqual(reverify(self.s)["selected"], 2)
        self.restart()
        self.assertEqual(len(records(self.s, "with-history")), 2)
        self.assertEqual(self.s.claim("source-only")["verdict"], "formally proved")
        self.assertEqual(reverify(self.s)["selected"], 0)

    def test_stale_result_and_pause(self):
        self.submit("a")
        self.s.pause(True)
        with self.assertRaises(PermissionError):
            reverify(self.s, all_proofs=True)
        self.s.pause(False)
        other = Store(self.root)
        self.addCleanup(other.db.close)

        def retire(request):
            formal.supersede(other, "a")
            return {"decision": "accept", "reason": "too late"}

        with patch.object(proof_verifier.Verifier, "review", side_effect=retire):
            self.assertEqual(
                reverify(self.s, all_proofs=True)["results"][0]["status"], "stale"
            )
        self.assertEqual(len(records(self.s)), 1)
        with self.assertRaises(ValueError):
            self.s.claim("a")

    def test_exclusion_recovery(self):
        discovery.plan(self.s)
        rule = discovery.RULE
        formal.submit(
            self.s,
            rule,
            [],
            "author",
            {
                "reviewer": "reader",
                "meaning": "arithmetic",
                "approved": True,
                "specs": [self.s.claim(rule)["spec"]],
            },
            "fun _ _ hb hh => Nat.le_trans hb (Nat.mul_le_mul_left 4 hh)",
        )
        discovery.cover(self.s, [generate(228)])
        reverify(self.s, all_proofs=True)
        self.assertEqual(
            self.s.sql("SELECT proof FROM exclusions").fetchone()[0],
            self.s.claim(rule)["evidence"],
        )
        self.install(reject=rule)
        reverify(self.s, verifier="v2.0")
        self.assertFalse(self.s.sql("SELECT 1 FROM exclusions").fetchone())
        self.assertEqual(
            self.s.sql(
                "SELECT count(*) FROM jobs WHERE kind='direct' AND state='ready'"
            ).fetchone()[0],
            1,
        )

    def test_cli(self):
        def cli(*args, expected=0):
            proc = subprocess.run(
                [sys.executable, "-m", "lab", "--root", self.root, *args],
                check=False,
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, expected, proc.stderr)
            if expected == 2:
                self.assertNotIn("Traceback", proc.stderr)
                return proc.stderr
            return json.loads(proc.stdout)

        self.submit("a")
        error = cli("reverify", "--all", "--verifier", "missing", expected=2)
        self.assertIn("unknown verifier", error)
        self.assertEqual(len(cli("verification-history", "a")), 1)
        self.install(reject="a")
        cli("reverify", "--all", "--verifier", "v2.0", expected=1)
        self.assertEqual(cli("verification-history", "a")[-1]["status"], "rejected")
        self.assertIn("suspended", (self.root / "note.md").read_text())
        cli("reverify", "--affected-only", "--verifier", "builtin-v1")
        self.assertEqual(self.s.claim("a")["verdict"], "formally proved")
        pilot.report(self.s)
        self.assertIn("builtin-v1", (self.root / "note.md").read_text())
