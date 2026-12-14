import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lab import formal, pilot
from lab.store import Store


class LabTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 0
        self.restart()

    def restart(self):
        self.store = Store(self.root, lambda: self.now)
        self.addCleanup(self.store.db.close)

    def test_atomic_completion(self):
        s = self.store
        pilot.seed(s)
        job = s.lease()
        self.assertIsNone(s.lease())

        def crash(*args):
            pilot.route(*args)
            raise RuntimeError("crash before commit")

        result = {"argument": ["candidate"]}
        with self.assertRaises(RuntimeError):
            s.finish(job, result, crash)
        self.assertEqual(s.claim(pilot.A)["verdict"], "open")
        self.assertTrue(s.finish(job, result, pilot.route))
        self.restart()
        self.assertFalse(self.store.finish(job, result, pilot.route))
        self.assertEqual(self.store.lease()["kind"], "review")

    def test_expiry_pause_and_checkpoint(self):
        s = self.store
        pilot.seed(s)
        job = s.lease()
        s.save(job, {"saved": s.put({"argument": ["saved"]})})
        s.pause(True)
        self.now = 901
        self.restart()
        self.assertIsNone(self.store.lease())
        self.assertFalse(s.finish(job, {}, pilot.route))
        self.store.pause(False)
        self.assertTrue(pilot.step(self.store, lambda _: self.fail("repeated worker")))
        self.assertEqual(s.claim(pilot.A)["verdict"], "candidate proof")

    def test_limits_empty_and_parking(self):
        s = self.store
        pilot.seed(s)
        pilot.step(
            s, lambda _: {"unfinished": "lemma", "next": "split", "progress": "1"}
        )

        def resume(packet):
            self.assertEqual(packet["checkpoint"]["progress"], "1")
            return {}

        pilot.step(s, resume)
        pilot.step(s, lambda _: None)

        def changed(packet):
            self.assertTrue(packet["change_tactic"])
            return {}

        pilot.step(s, changed)
        self.assertIsNone(s.lease())
        self.assertEqual(s.sql("SELECT state FROM jobs").fetchone()[0], "parked")

        s.reopen("01-propose", "new lemma")
        self.assertTrue(pilot.step(s))
        self.assertEqual(s.claim(pilot.A)["verdict"], "candidate proof")

    def test_restart_before_replay(self):
        def cli(command):
            subprocess.run(
                [sys.executable, "-m", "lab", "--root", self.root, command],
                check=True,
                stdout=subprocess.DEVNULL,
            )

        cli("seed")
        for _ in range(3):
            cli("step")
        self.assertEqual(self.store.claim(pilot.B)["verdict"], "open")
        cli("run")
        self.assertEqual(self.store.claim(pilot.B)["verdict"], "refuted")
        self.assertEqual(self.store.claim(pilot.C)["verdict"], "open")
        note = self.root / "note.md"
        contents = note.read_text()
        note.unlink()
        cli("report")
        self.assertEqual(contents, note.read_text())
        self.assertEqual(
            self.store.sql("SELECT sum(attempts) FROM jobs").fetchone()[0], 5
        )

    def test_corruption_and_stale_job(self):
        s = self.store
        pilot.seed(s)
        job = s.lease()
        formal.supersede(s, pilot.A)
        self.assertFalse(s.finish(job, {}, pilot.route))
        path = s.objects / job["input"]
        path.write_text("bad")
        with self.assertRaises(RuntimeError):
            s.read(job["input"])

    def submit(self, name, deps, term):
        review = {
            "reviewer": "reader",
            "approved": True,
            "meaning": "True is the frozen proposition",
            "specs": [self.store.claim(n)["spec"] for n in deps + [name]],
        }
        return formal.submit(self.store, name, deps, "author", review, term)

    def test_formal_graph(self):
        s = self.store
        for name in "abcd":
            s.freeze(name, {"statement": name, "lean": "True", "scope": "test"})
        self.submit("b", ["a"], "fun h => h")
        self.assertEqual(s.claim("b")["verdict"], "open")
        self.submit("c", ["b"], "fun h => h")
        self.submit("d", ["b"], "fun h => h")
        self.submit("d", [], "True.intro")
        with self.assertRaisesRegex(ValueError, "circular"):
            self.submit("a", ["c"], "fun h => h")
        self.submit("a", [], "True.intro")
        self.assertEqual(s.claim("c")["verdict"], "formally proved")
        formal.supersede(s, "a")
        self.assertEqual(s.claim("c")["verdict"], "open")
        self.assertEqual(s.claim("d")["verdict"], "formally proved")

    def test_reject(self):
        for term in (
            "sorry",
            "admit",
            "by native_decide",
            "axiom x : False",
            "True.intro",
            "fun h => h",
            "True.intro) def x := (0",
        ):
            with self.subTest(term=term), self.assertRaises(ValueError):
                formal.verify("False", term)
        s = self.store
        s.freeze("v", {"statement": "False", "lean": "True"})
        for specs, approved in [(["old"], True), ([s.claim("v")["spec"]], False)]:
            with self.assertRaisesRegex(ValueError, "meaning review"):
                formal.submit(
                    s,
                    "v",
                    [],
                    "author",
                    {
                        "reviewer": "reader",
                        "specs": specs,
                        "approved": approved,
                        "meaning": "mismatch",
                    },
                    "True.intro",
                )
