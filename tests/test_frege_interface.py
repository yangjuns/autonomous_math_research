"""Offline syntax and corruption tests. Never create a successful build receipt."""
import base64
from hashlib import sha256
from pathlib import Path
import unittest
import zlib

from tools import frege_interface as interface
from tools import frege_receipt as baseline


ROOT = Path(__file__).resolve().parents[1]
GRAPH = ROOT / ".lab/frege-source/Graph.lean"
PUBLIC = ROOT / "docs/HITTING_READBACK.md"  # Different, already published proof.


def declaration(name):
    # Explicitly attach just the section variables used by each source theorem.
    if name == interface.LOG:
        prefix = "{b D p q ℓ : ℕ} {ι : Type} [Fact q.Prime] [Fact p.Prime] [Fintype ι]"
    else:
        prefix = "{b D p q ℓ r : ℕ} {ι : Type} [Fact p.Prime] [Fact q.Prime] [Fintype ι]"
    return " ".join((name, prefix, interface._BODY[name]))


class DeclarationTests(unittest.TestCase):
    def test_sender(self):
        script = (ROOT / "deploy/cloud-frege-interface.sh").read_text()
        self.assertIn(interface.GRAPH + "  ModFrege/Graph.lean", script)
        lines = ["import ModFrege.Graph"]
        for command in ("#check", "#print axioms"):
            lines.extend(command + " " + name for name in interface.TARGETS)
        self.assertIn("\n".join(lines) + "\n", script)

    @unittest.skipUnless(GRAPH.is_file(), "public Graph.lean snapshot unavailable")
    def test_frozen_theorems(self):
        source = GRAPH.read_bytes()
        self.assertEqual(sha256(source).hexdigest(), interface.GRAPH)
        for name in interface.TARGETS:
            short = name.rsplit(".", 1)[1]
            body = source.decode().split("theorem " + short + " ", 1)[1].split(" := by", 1)[0]
            self.assertEqual(interface._tokens(body), interface._tokens(interface._BODY[name]))

    def test_parameters_and_qualification(self):
        for name in interface.TARGETS:
            line = declaration(name)
            interface._statement(name, line)
            line = (line.replace("Fact p.Prime", "inst✝¹ : Fact (Nat.Prime p)")
                    .replace("Fact q.Prime", "inst✝ : Fact (Nat.Prime q)")
                    .replace("S.log2", "Nat.log2 S").replace("{S k : ℕ}", "{S : ℕ} {k : ℕ}")
                    .replace("Round", "ModFrege.Ports.Round").replace("Net", "ModFrege.Net")
                    .replace("Edge", "ModFrege.Ports.Edge").replace("formula", "ModFrege.Ports.formula")
                    .replace("Refutation", "ModFrege.Refutation").replace(") (", ")\n  ("))
            interface._statement(name, line)

    def test_missing_or_mutated_hypotheses(self):
        changes = (("Fact p.Prime", "p"), ("Fact q.Prime", "q"), ("Fintype ι", "Fintype q"),
                   ("b D", "b b"), ("Round", "Rounding"), ("8*D", "4*D"), ("2 ≤ b", "1 ≤ b"),
                   ("p ≠ q", "p = q"), ("q ≤ 3", "q ≤ 5"), ("Refutation G", "Refutation H"),
                   ("ℓ*k", "ℓ+k"), ("1 ≤ ℓ", "0 ≤ ℓ"), ("ι ≤ S", "ι ≥ S"), ("D+1", "D"),
                   ("48*", "4 8*"), ("S.log2", "S.log"), ("16*", "1*"), ("r+1", "r"),
                   ("2^r <", "2^r ≤"), ("^ℓ ≤ D", "^ℓ < D"))
        for name in interface.TARGETS:
            line = declaration(name)
            for old, new in changes:
                if old in line:
                    with self.subTest(name=name, old=old), self.assertRaises(ValueError):
                        interface._statement(name, line.replace(old, new, 1))

    def test_wrong_or_corrupt_reports(self):
        first, second = map(declaration, interface.TARGETS)
        lines = first + "\n" + second + "\n"
        # Deliberately invalid extra axiom. No assumption about actual axiom sets.
        bad = ("'" + interface.LOG + "' depends on axioms: [unknown]\n"
               "'" + interface.LOWER + "' depends on axioms: [unknown]\n")
        for text, reason in ((lines, "axiom report"), (lines + bad, "axiom set"),
                             (first + second + "\n" + bad, "lower statement"),
                             (second + "\n" + first + "\n" + bad, "lower statement"),
                             (lines + bad + bad, "axiom report"), (lines + bad + "extra", "extra"),
                             (lines + bad + "error", "unsafe"), (lines + bad + "sorryAx", "unsafe"),
                             (lines + PUBLIC.read_text(), "axiom report")):
            with self.assertRaisesRegex(ValueError, reason):
                interface._inspect(text)


class WireTests(unittest.TestCase):
    run_id = "0" * 32
    prefix = "FREGE_BUILD " + run_id + " "
    audit = prefix + "AUDIT InstanceAudit"
    end = prefix + "OK invalid"  # Intentionally incomplete dual audit.

    def setUp(self):
        self.raw = PUBLIC.read_bytes()
        self.digest = sha256(self.raw).hexdigest()
        self.encoded = base64.b64encode(self.raw).decode()
        chunks = [self.encoded[i:i+640] for i in range(0, len(self.encoded), 640)]
        self.data = [self.prefix + f"INTERFACE {i}:{len(chunks)}:{chunk}"
                     for i, chunk in enumerate(chunks, 1)]
        self.checksum = self.prefix + "INTERFACE_SHA " + self.digest

    def test_exact_bytes_preserve_baseline(self):
        lines = [self.audit, *self.data, self.checksum, self.end]
        original, encoded, digest = interface._separate(lines + lines, self.run_id)
        self.assertEqual(original, [self.audit, self.end])
        self.assertEqual(interface._decode(encoded, digest).encode(), self.raw)
        with self.assertRaisesRegex(ValueError, "stage"):
            interface.verify(lines, self.run_id)
        with self.assertRaises(ValueError):
            baseline.verify(lines, self.run_id)

    def test_corrupt_and_oversized_data(self):
        for raw in (b"", b"\xff", b"x" * (64*480+1), zlib.compress(self.raw, 9)):
            with self.assertRaises(ValueError):
                interface._decode(base64.b64encode(raw).decode(), sha256(raw).hexdigest())
        for encoded in (self.encoded, "!", "YQ===", "YR=="):
            with self.assertRaises(ValueError):
                interface._decode(encoded, sha256(b"a").hexdigest())

    def test_truncation_order_and_bounds(self):
        data, digest, end, audit = self.data, self.checksum, self.end, self.audit
        self.assertGreater(len(data), 1)
        for lines in ([audit, end], [*data, digest, end], [*data, audit, digest, end],
                      [audit, digest, *data, end], [audit, *data, end], [audit, *data, digest],
                      [audit, *data, digest, digest[:-1] + "z", end], [audit, end, *data, digest],
                      [audit, *data, digest, self.prefix + "INTERFACE 1:1:AAAA", end],
                      [audit, *data[1:], digest, end], [audit, *data[:-1], digest, end],
                      [audit, *reversed(data), digest, end], [audit, data[0][:-1], *data[1:], digest, end],
                      [audit, data[0], self.prefix + "DATA invalid", *data[1:], digest, end],
                      [audit, self.prefix + "INTERFACE 1:65:" + "a"*640, *data[1:], digest, end],
                      [audit, self.prefix + "INTERFACE 1:1:" + "a"*641, digest, end],
                      [audit, *data, digest, self.prefix + "ERROR CHECK:100:71", end]):
            with self.assertRaises(ValueError):
                interface._separate(lines, self.run_id)
