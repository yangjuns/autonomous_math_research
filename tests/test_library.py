import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lab import discovery, formal, history, library, pilot
from lab.sat_methods import constant_cover, proposals
from lab.store import Store


class LibraryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.now = 0
        self.restart()
        self.path_tool = proposals("repair", {})[0]

    def restart(self):
        self.s = Store(self.root, lambda: self.now)
        self.addCleanup(self.s.db.close)

    def test_unfinished_retired_transfer_and_revision(self):
        pilot.seed(self.s)
        pilot.step(
            self.s,
            lambda packet: {
                "tools": [self.path_tool],
                "unfinished": "missing general proof",
                "next": "check the signs",
            },
        )
        cp = self.s.read(self.s.sql("SELECT checkpoint FROM jobs").fetchone()[0])
        self.assertEqual(history.direct(self.s)["tool_records"], cp["tool_records"])
        self.restart()
        formal.supersede(self.s, pilot.A)
        (original,) = library.search(self.s, "fixed SET paths")
        self.assertEqual(original["origin"], original["records"][0]["attempt"])
        pilot.tool_trial(self.s)
        while pilot.step(self.s):
            pass
        (first,) = library.search(self.s)
        apps = {r["target"]: r for r in first["records"] if r["application"]}
        self.assertEqual(apps["transfer-single-v1"]["kind"], "applied")
        failed = apps["transfer-mixed-v1"]
        self.assertEqual(failed["kind"], "failed")
        self.assertIn("outside", failed["application"]["checks"][0])
        self.assertEqual(self.s.claim(failed["target"])["verdict"], "open")
        self.assertEqual(self.s.sql("SELECT count(*) FROM arguments").fetchone()[0], 0)
        change = dict(
            self.path_tool, limits="mixed signs", predecessor=original["version"]
        )
        updated = library.submit(self.s, change)
        self.assertEqual(updated["kind"], "revised")
        self.assertEqual(library.submit(self.s, change)["kind"], "rediscovered")
        with self.assertRaisesRegex(ValueError, "stale"):
            library.submit(self.s, dict(change, gap="another change"))
        self.restart()
        (new,) = library.search(self.s)
        self.assertEqual(new["predecessor"], first["version"])
        self.assertEqual(library.search(self.s, all_versions=True), [first, new])
        pilot.report(self.s)
        note = (self.root / "note.md").read_text()
        self.assertIn(failed["record"], note)
        self.assertIn(new["version"], note)

    def test_scripted_workers_reuse_and_isolation(self):
        s = self.s
        pilot.seed(s)

        def observe(packet):
            if packet["kind"] in ("review", "replay"):
                self.assertNotIn("library", packet)
                self.assertNotIn("hit-clause-triples", json.dumps(packet))
            return pilot.execute(packet)

        while pilot.step(s, observe):
            pass
        discovery.prepare_fit(s)
        while pilot.step(s, observe):
            pass
        (entry,) = library.search(s, "adaptive paths")
        app = entry["records"][-1]
        self.assertEqual(app["target"], "width4-slope-2-v1")
        self.assertEqual(app["kind"], "applied")
        proof = s.read(s.claim(app["target"])["evidence"])
        self.assertIn(entry["tool"]["rule"], proof["argument"][1])
        self.assertEqual(s.claim(app["target"])["verdict"], "candidate proof")
        with patch(
            "lab.library.search", side_effect=AssertionError("read private tools")
        ):
            for flag in ("blind", "independent"):
                self.assertEqual(
                    library.context(s, {"kind": "proof"}, {flag: True}, {"slope": 2}),
                    {},
                )
            for role in ("review", "replay", "blind", "unknown"):
                self.assertEqual(
                    library.context(s, {"kind": role}, {}, {"obstacle": "paths"}), {}
                )
        other = Store(self.root / "other")
        self.addCleanup(other.db.close)
        self.assertEqual(library.search(other), [])

    def test_standalone_trial(self):
        self.assertEqual(constant_cover(4), [0, 1])
        self.assertIsNone(constant_cover(5))
        pilot.tool_trial(self.s)
        while pilot.step(self.s):
            pass
        (item,) = library.search(self.s)
        self.assertCountEqual(
            [r["kind"] for r in item["records"]], ["proposed", "applied", "failed"]
        )
        pilot.tool_trial(self.s)
        self.assertFalse(pilot.step(self.s))

    def test_failed_output_and_bad_application(self):
        s = self.s
        pilot.seed(s)
        # This proposal is unrelated to the retry's "qualifying fixed set" search.
        draft = {
            "id": "unrelated",
            "obstacle": "Compare graph degrees",
            "rule": "Count incident edges",
            "hypotheses": ["No loops"],
        }
        pilot.step(s, lambda _: {"tools": [draft]})
        (item,) = library.search(s)
        self.assertEqual(s.claim(pilot.A)["verdict"], "open")
        app = {
            "version": item["version"],
            "target": pilot.A,
            "checks": [],
            "mapping": "tree",
            "outcome": "applied",
            "reason": "try a path",
        }
        with self.assertRaisesRegex(ValueError, "one check"):
            library.submit(s, app, application=True)
        with self.assertRaisesRegex(ValueError, "unknown tool"):
            library.submit(s, dict(app, version="bad"), application=True)
        with self.assertRaisesRegex(ValueError, "invalid tool fields"):
            library.submit(s, dict(self.path_tool, verdict="formally proved"))
        pilot.step(
            s,
            lambda _: {
                "argument": ["gap"],
                "applications": [
                    {
                        "version": item["version"],
                        "checks": ["ok"],
                        "mapping": "tree",
                        "outcome": "applied",
                        "reason": "try a path",
                    }
                ],
            },
        )
        self.assertEqual(s.claim(pilot.A)["verdict"], "open")
        self.assertEqual(library.search(s), [item])

    def test_saved_result_recovery_and_expired_lease(self):
        s = self.s
        pilot.seed(s)
        job = s.lease()
        research = {"tools": [self.path_tool], "applications": [], "visible": set()}
        self.now += 901
        self.assertFalse(s.save(job, {}, research=research))
        self.assertEqual(library.search(s), [])
        with (
            patch.object(s, "finish", side_effect=RuntimeError("crash")),
            self.assertRaises(RuntimeError),
        ):
            pilot.step(
                s, lambda _: {"argument": ["try this"], "tools": [self.path_tool]}
            )
        before = library.search(s)
        self.assertEqual(len(before), 1)
        self.now += 901
        self.restart()
        pilot.step(self.s, lambda _: self.fail("worker ran twice"))
        self.assertEqual(library.search(self.s), before)
        self.assertEqual(self.s.claim(pilot.A)["verdict"], "candidate proof")

    def test_operator_commands_and_stale_guarantee(self):
        def cli(*args):
            output = subprocess.check_output(
                [sys.executable, "-m", "lab", "--root", self.root, *args]
            )
            return json.loads(output)

        pilot.seed(self.s)
        file = self.root / "method.json"
        file.write_text(
            json.dumps(
                {
                    "id": "toy",
                    "obstacle": "measure overlap",
                    "rule": "count shared inputs",
                    "hypotheses": ["finite"],
                    "claims": [pilot.A],
                }
            )
        )
        v = cli("save-tool", file)["version"]
        file.write_text(
            json.dumps(
                {
                    "target": pilot.A,
                    "version": v,
                    "mapping": "one set",
                    "checks": ["size three"],
                    "outcome": "inconclusive",
                    "reason": "need two sets",
                }
            )
        )
        self.assertEqual(cli("apply-tool", file)["version"], v)
        (entry,) = cli("tools", "overlap inputs", "--id", "toy", "--all-versions")
        self.assertEqual(entry["guarantees"], {pilot.A: "open"})
        self.assertEqual(len(entry["records"]), 2)
        formal.supersede(self.s, pilot.A)
        self.assertEqual(cli("tools")[0]["guarantees"], {pilot.A: "superseded"})
