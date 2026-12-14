import subprocess
import tempfile
import unittest
from pathlib import Path

from lab import discovery as d
from lab import formal, history, pilot, privacy, workflow
from lab.generator import generate
from lab.store import Store, encode


class Trial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 100
        self.restart()

    def restart(self):
        self.s = Store(self.root, lambda: self.now)
        self.addCleanup(self.s.db.close)

    def test_pages(self):
        s = self.s
        pilot.seed(s)
        crashed = s.lease()
        self.now += 901
        retry = s.lease()
        self.assertEqual(s.claim(pilot.A)["verdict"], "open")
        self.assertTrue(s.finish(retry, {"argument": "test"}, pilot.route))
        ids = []
        for status in ["failed", "rejected", "inconclusive", "cancelled", "success"]:
            t = history.start(s, "proof", "proof", "input")
            history.outcome(s, t, status, s.put(status))
            ids.append(t)
        initial = history.page(s, 3)
        history.acknowledge(s, initial)
        next_page = history.page(s, 2)
        late = history.start(s, "late", "check", "input")
        self.restart()
        self.assertEqual(history.page(self.s, 2), next_page)
        decision = history.direct(self.s)
        self.assertIn(ids[0], decision["contrary"])
        self.assertIn(ids[-1], decision["supporting"])
        self.assertEqual([r["attempt"] for r in history.page(self.s)], [late])
        history.direct(self.s)
        self.assertEqual(history.page(self.s), [])
        self.assertEqual(
            s.sql(
                "SELECT parent FROM history WHERE attempt=?", (retry["token"],)
            ).fetchone()[0],
            crashed["token"],
        )

    def test_quiet_week(self):
        self.assertIsNone(workflow.tick(self.s))
        self.now += history.WEEK * 3
        self.s.pause(True)
        self.restart()
        self.assertIsNone(workflow.tick(self.s))
        self.s.pause(False)
        self.assertIsNone(workflow.tick(self.s)["proposal"])
        self.restart()
        self.assertIsNone(workflow.tick(self.s))
        self.assertEqual(
            self.s.sql("SELECT count(*) FROM evaluations").fetchone()[0], 1
        )

    def owner(self):
        # Synthetic key for test data only.
        self.private = self.root / "test.key"
        subprocess.run(
            ["openssl", "genpkey", "-algorithm", "ED25519", "-out", self.private],
            check=True,
        )
        public = subprocess.check_output(
            ["openssl", "pkey", "-in", self.private, "-pubout"], text=True
        )
        workflow.pin_owner(self.s, public)

    def sign(self, body):
        path = self.root / "message"
        path.write_bytes(encode(body))
        return subprocess.check_output(
            [
                "openssl",
                "pkeyutl",
                "-sign",
                "-inkey",
                self.private,
                "-rawin",
                "-in",
                path,
            ]
        )

    def simulate(self, extra=0):
        for tactic in ["literature", "review"]:
            for i in range(2):
                token, new = history.lookup(
                    self.s, f"{tactic}-{i}", "frozen-query", tactic
                )
                if new:
                    history.outcome(
                        self.s, token, "success", "evidence", cents=40 + extra
                    )
        self.now += history.WEEK
        return workflow.tick(self.s)

    def test_approval(self):
        self.owner()
        result = self.simulate()
        key = result["revision"]
        self.assertEqual(len(result["metrics"]["review_ids"]), 2)
        self.assertEqual(len(result["proposal"]["evidence"][0]), 2)
        self.assertFalse(history.config(self.s)["shared"])
        with self.assertRaises(PermissionError):
            workflow.decide(self.s, key, "approve", b"model")
        signature = self.sign({"decision": "approve", "revision": key, "base": 1})
        with self.assertRaises(ValueError):
            workflow.decide(self.s, "edited", "approve", signature)
        workflow.decide(self.s, key, "approve", signature)
        self.restart()
        with self.assertRaises(ValueError):
            workflow.decide(self.s, key, "approve", signature)
        self.assertEqual(history.config(self.s)["version"], 2)
        result = self.simulate()
        self.assertEqual(result["effects"][0]["saved_cents"], 40)
        self.assertEqual(result["effects"][0]["status"], "helped")
        self.assertEqual(len(result["metrics"]["review_ids"]), 2)
        self.assertEqual(self.simulate(100)["effects"][0]["status"], "regression")

    def test_reject_after_pivot(self):
        self.owner()
        key = self.simulate()["revision"]
        pilot.seed(self.s)
        while pilot.step(self.s):
            pass
        self.assertEqual(history.direct(self.s)["action"], "pivot")
        workflow.decide(
            self.s,
            key,
            "reject",
            self.sign({"decision": "reject", "revision": key, "base": 1}),
        )
        self.assertEqual(history.config(self.s)["version"], 1)
        self.assertEqual(self.s.claim(pilot.B)["verdict"], "refuted")

    def test_privacy(self):
        self.owner()
        for kind in ("search", "model"):
            with self.assertRaises(PermissionError):
                privacy.check_request(kind, "private construction")
        pilot.seed(self.s)
        for _ in range(3):
            pilot.step(self.s)
        dest = "mock://reviewer"
        with self.assertRaises(ValueError):
            privacy.preview(self.s, pilot.B, dest)
        pilot.step(self.s)
        message = privacy.preview(self.s, pilot.B, dest)
        sig = self.sign(message)
        self.restart()
        with self.assertRaises(PermissionError):
            privacy.release(self.s, pilot.B, dest, b"")
        with self.assertRaises(PermissionError):
            privacy.release(self.s, pilot.B, "mock://other", sig)
        self.s.sql("UPDATE packets SET draft=?", (self.s.put("edited"),))
        with self.assertRaises(PermissionError):
            privacy.release(self.s, pilot.B, dest, sig)
        self.s.sql("UPDATE packets SET draft=?", (message["files"]["draft.md"],))
        self.assertIn("draft.md", privacy.release(self.s, pilot.B, dest, sig))
        with self.assertRaises(PermissionError):
            privacy.release(self.s, pilot.B, dest, sig)

    def test_discovery(self):
        d.plan(self.s)
        for _ in range(2):
            pilot.step(self.s)
        self.restart()
        while pilot.step(self.s):
            pass
        result = d.summary(self.s)
        self.assertEqual(result["cases"], 256)
        self.assertEqual(
            {k: (v["count"], v["h"], v["b"]) for k, v in result["table"].items()},
            {
                "4": (4, 6, 6),
                "3+1": (48, 5, 6),
                "2+2": (36, 4, 6),
                "2+1+1": (144, 4, 6),
                "1+1+1+1": (24, 3, 6),
            },
        )
        f = generate(228)
        f[0][2] *= -1
        d.compare_reduction(f)
        with self.assertRaises(ValueError):
            d.compare_reduction(f, lambda _: generate(0))
        with self.assertRaises(ValueError):
            d.validate([generate(0), generate(0)], 0, 2)
        self.assertEqual(result["cost"]["baseline"]["checked"], 256)

    def test_generator_is_pinned_and_isolated(self):
        script = self.root / "candidate.py"
        script.write_text(f"""import os
assert not os.path.exists({str(self.root / "lab.db")!r})
assert not os.path.exists('/lab/sat.py')
print('[]')
""")
        d.plan(self.s, script)
        script.write_text("raise Exception('changed')")
        for _ in range(2):
            pilot.step(self.s)
        event = self.s.sql(
            "SELECT * FROM history WHERE tactic='generate' AND outcome='failed'"
        ).fetchone()
        self.assertEqual(self.s.read(event["evidence"]), "batch bounds")
        self.assertEqual(d.summary(self.s)["cases"], 0)

    def test_stale_architecture(self):
        from unittest.mock import patch

        self.owner()
        key = self.simulate()["revision"]
        signature = self.sign({"decision": "approve", "revision": key, "base": 1})
        with (
            patch("lab.workflow.architecture", return_value="changed"),
            self.assertRaises(ValueError),
        ):
            workflow.decide(self.s, key, "approve", signature)
        self.assertFalse(history.config(self.s)["shared"])

    def test_exclusion(self):
        s = self.s
        d.plan(s)
        inside = generate(228)
        outside = generate(228)
        outside[1][2] = outside[0][2]
        self.assertTrue(d.member(inside))
        self.assertFalse(d.member(outside))
        self.assertFalse(d.can_skip(s, inside, d.TARGET, d.MODEL))
        review = {
            "reviewer": "synthetic reader",
            "approved": True,
            "meaning": "Arithmetic implication only",
            "specs": [s.claim(d.RULE)["spec"]],
        }
        formal.submit(
            s,
            d.RULE,
            [],
            "synthetic author",
            review,
            "fun _ _ hb hh => Nat.le_trans hb (Nat.mul_le_mul_left 4 hh)",
        )
        self.assertFalse(d.can_skip(s, inside, "different", d.MODEL))
        d.cover(s, [inside, inside, outside])
        self.assertEqual(s.sql("SELECT count(*) FROM exclusions").fetchone()[0], 1)
        formal.supersede(s, d.RULE)
        self.assertEqual(s.sql("SELECT count(*) FROM exclusions").fetchone()[0], 0)
        self.assertEqual(
            s.sql(
                "SELECT count(*) FROM jobs WHERE kind='direct' AND state='ready'"
            ).fetchone()[0],
            2,
        )

    def test_fit(self):
        s = self.s
        pilot.seed(s)
        while pilot.step(s):
            pass
        d.prepare_fit(s)
        while pilot.step(s):
            pass
        data = s.read(s.sql("SELECT output FROM jobs WHERE kind='mine'").fetchone()[0])
        self.assertEqual(data["versions"], [1, 2])
        self.assertEqual(data["constraints"][0]["b"], 3)
        self.assertEqual(s.claim("width4-slope-2-v1")["verdict"], "candidate proof")
        self.assertEqual(s.claim(pilot.C)["verdict"], "open")
