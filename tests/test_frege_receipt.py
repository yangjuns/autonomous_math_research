"""Parser checks only. No fabricated successful baseline, VM, Lean or network calls."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
import unittest
import zlib

from tools import frege_receipt as receipt


ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "docs/HITTING_READBACK.md"  # real Lean output from a different release
SOURCE = ROOT / ".lab/frege-source"


def encoded(raw):
    return base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


class PublicInputs(unittest.TestCase):
    def test_sender_pins(self):
        script = (ROOT / "deploy/cloud-frege-baseline.sh").read_text()
        for key, pin in (("commit", receipt.COMMIT), ("mathlib", receipt.MATHLIB),
                         ("archive", receipt.TOOLCHAIN)):
            self.assertIn(f"readonly {key}={pin}\n", script)

    @unittest.skipUnless((SOURCE / "ModularLower.lean").is_file(), "public source snapshot unavailable")
    def test_local_public_declarations(self):
        for name, targets in receipt.TARGETS.items():
            source = (SOURCE / (name + ".lean")).read_text()
            self.assertEqual(tuple(re.findall(r"^#print axioms ([\w.]+)$", source, re.M)), targets)
        source = (SOURCE / "ModularLower.lean").read_text()
        modules = source.partition("let modules := #[")[2].partition("]")[0]
        self.assertEqual(tuple(re.findall(r"\x60(\w+)", modules)), receipt.GROUPS)
        allowed = source.partition("let allowed := #[")[2].partition("]")[0]
        self.assertEqual(set(re.findall(r"\x60\x60([\w.]+)", allowed)), receipt.AXIOMS)
        packages = json.loads((SOURCE / "lake-manifest.json").read_bytes())["packages"]
        self.assertEqual([p["rev"] for p in packages if p["name"] == "mathlib"], [receipt.MATHLIB])
        assets = json.loads((SOURCE / "release.json").read_bytes())["assets"]
        self.assertEqual([a["digest"] for a in assets if a["name"] == "lean-4.36.0-rc2-linux.tar.zst"],
                         ["sha256:" + receipt.TOOLCHAIN])

    def test_real_lean_output_and_line_breaks(self):
        text = PUBLIC.read_text().split("~~~text\n")[1].split("~~~")[0]
        members = []
        for line in text.strip().splitlines():
            match = receipt._REPORT.fullmatch(line)
            self.assertIsNotNone(match)
            folded = line.replace("axioms: ", "axioms:\n  ").replace(", ", ",\n  ")
            wrapped = receipt._REPORT.fullmatch(folded)
            self.assertIsNotNone(wrapped)
            members.append(receipt._members(match[2]))
            self.assertEqual(receipt._members(wrapped[2]), members[-1])
        self.assertIn([], members)
        self.assertIn(["propext", "Quot.sound"], members)
        self.assertIn(["propext", "Classical.choice", "Quot.sound"], members)
        for name in receipt.TARGETS:
            with self.assertRaises(ValueError):
                receipt._inspect(name, text, receipt.PUBLIC_TOTAL)

    def test_bad_members(self):
        for deps in ("", " ", "propext,propext", "propext,", "propext, sorryAx",
                     "Classical.choice,\n  axiom", "Quot.soundX"):
            with self.assertRaises(ValueError):
                receipt._members(deps)


class Transport(unittest.TestCase):
    def test_exact_bytes(self):
        raw = PUBLIC.read_bytes()
        self.assertEqual(receipt._unpack(encoded(raw), sha256(raw).hexdigest()).encode(), raw)
        with self.assertRaises(ValueError):
            receipt._unpack(encoded(raw), "0" * 64)

    def test_reject_corrupt_frames(self):
        raw = PUBLIC.read_bytes()
        packed = zlib.compress(raw, 9)
        for bad in (packed[:-1], packed + b"!", packed + packed, raw):
            with self.assertRaises(ValueError):
                receipt._unpack(base64.b64encode(bad).decode("ascii"), sha256(raw).hexdigest())
        for bad in ("@", "", encoded(raw) + "\n", "x" * (receipt.MAX_ENCODED + 1)):
            with self.assertRaises(ValueError):
                receipt._unpack(bad, sha256(raw).hexdigest())

    def test_bounded_decoding(self):
        for raw in (b"a" * (receipt.MAX_RAW + 1), b"", b"\xff"):
            with self.assertRaises(ValueError):
                receipt._unpack(encoded(raw), sha256(raw).hexdigest())


class RejectIncomplete(unittest.TestCase):
    # Syntax tests use an all-zero id and damaged or incomplete inputs only.
    run_id = "0" * 32
    prefix = f"FREGE_BUILD {run_id} "
    header = ("START 1", "SOURCE " + receipt.COMMIT, "TOOLCHAIN " + receipt.TOOLCHAIN,
              "CACHE " + receipt.MATHLIB, "BUILD 2", "AUDIT ModularLower", "AUDIT InstanceAudit")

    def check_bad(self, parts, why):
        with self.assertRaisesRegex(ValueError, why):
            receipt.verify([self.prefix + p for p in parts], self.run_id)

    def test_wrong_run_or_prefix(self):
        for run in (None, "A" * 32, "0" * 31, "0" * 33, "1" * 32):
            with self.assertRaises(ValueError):
                receipt.verify([self.prefix + "START 1"], run)
        for lines in (None, [], [None], ["START 1"], [self.prefix + "START 1\nOK"],
                      [self.prefix + "START ١"]):
            with self.assertRaises(ValueError):
                receipt.verify(lines, self.run_id)

    def test_header(self):
        self.check_bad(self.header, "incomplete")
        for idx in (1, 2, 3, 5, 6):
            self.check_bad([*self.header[:idx], self.header[idx] + "x"], "unexpected")
        self.check_bad(self.header[1:], "stage")
        self.check_bad([*self.header, "ERROR CHECK:100:65"], "failed")
        self.check_bad([*self.header, "OK 0"], "missing data")

    def test_progress(self):
        self.check_bad([*self.header[:2], "PROGRESS SOURCE:2:11", "PROGRESS SOURCE:3:7"], "progress")
        self.check_bad([*self.header[:2], "PROGRESS CACHE:2:1"], "progress")
        self.check_bad([*self.header[:4], "PROGRESS CACHE:3:1", *self.header[4:]], "timestamp")
        self.check_bad([*self.header, "PROGRESS InstanceAudit:3:0"], "incomplete")

    def test_fragments(self):
        for bad in ("InstanceAudit:1:1:AA", "ModularLower:1:1:" + "x"*641, "ModularLower:1:1:-"):
            self.check_bad([*self.header, "DATA " + bad], "fragment")
        first = "DATA ModularLower:1:2:AA"
        for bad in ("1:2:BB", "2:3:BB", "3:2:BB"):
            self.check_bad([*self.header, first, "DATA ModularLower:" + bad], "sequence")
        self.check_bad([*self.header, first, first], "incomplete")
        self.check_bad([*self.header, first, "OK 0"], "missing data")
        self.check_bad([*self.header, "DATA ModularLower:1:257:AA"], "sequence")

    def test_group_total_cannot_replace_groups(self):
        for tail in ("", "RankApprox: 0", "RankApprox: 1\nRankApprox: 2",
                     "Axiom check passed for 1459 project theorems (including private and generated lemmas)."):
            with self.assertRaises(ValueError):
                receipt._counts(tail, receipt.PUBLIC_TOTAL)
