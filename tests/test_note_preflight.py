"""Synthetic release trees only. No compiler, network, publication or real release writes."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import note_preflight as note


SOURCE = """import Std
namespace Demo
theorem first : True := by trivial
/- A nested /- comment -/
theorem ghost : True := by trivial
-/
section
namespace Part
lemma second : True := by trivial -- theorem extra
end Part
end
end Demo
"""
TARGETS = "#print axioms Demo.first\n#print axioms Demo.Part.second\n"
PDF = b"%PDF-1.7\n\x00\xff~\\~/\n%%EOF"


class NotePreflight(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "release"
        self.folder = self.root / "new-note"
        self.folder.mkdir(parents=True)
        self.audit = self.folder / "AUDIT.md"
        self.manifest = self.root / "SHA256SUMS"
        self.write()

    def write(self, source=SOURCE, commands=TARGETS):
        (self.folder / "Main.lean").write_text(source)
        (self.folder / "paper.md").write_text("# Paper\n")
        rows = [f"{sha256((self.folder / name).read_bytes()).hexdigest()}  {name}\n"
                for name in ("paper.md", "Main.lean")]
        self.audit.write_text("# Audit\n" + "".join(rows) + commands)
        self.rehash()

    def rehash(self):
        rows = [f"{sha256(path.read_bytes()).hexdigest()}  new-note/{path.name}\n"
                for path in sorted(self.folder.iterdir())]
        self.manifest.write_text("".join(rows))

    def check(self):
        return note.check("new-note", self.root)

    def test_offline_cli_read_only_and_stable(self):
        (self.root / "verify.py").write_text("raise RuntimeError('never load me')")
        original = self.manifest.read_bytes()
        expected = sha256(original).hexdigest()
        # Neither the order nor other notes' digests affect this note's fingerprint.
        self.manifest.write_bytes(b"0"*64 + b"  new-note-extra/Main.lean\n"
                                  + b"".join(reversed(original.splitlines(keepends=True))))
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with (patch.object(note, "ROOT", self.root), redirect_stdout(StringIO()) as output,
              patch("subprocess.Popen", side_effect=AssertionError),
              patch("socket.socket", side_effect=AssertionError)):
            note.main(["new-note"])
        report = json.loads(output.getvalue())
        self.assertEqual((report["file_count"], report["target_count"]), (3, 2))
        self.assertEqual(report["fingerprint_sha256"], expected)
        for phrase in ("未运行 Lean", "独立语义复核", "公开回读"):
            self.assertIn(phrase, report["scope"])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        (self.folder / "paper.pdf").write_bytes(PDF)
        self.rehash()
        report = self.check()
        self.assertEqual(report["file_count"], 4)
        self.assertNotEqual(report["fingerprint_sha256"], expected)
        self.assertEqual(report["files"]["paper.pdf"], sha256(PDF).hexdigest())

    def test_audit_must_match_even_after_rehash(self):
        for name in ("paper.md", "Main.lean"):
            self.write()
            path = self.folder / name
            path.write_bytes(path.read_bytes() + b"\n")
            self.rehash()
            with self.subTest(name), self.assertRaisesRegex(ValueError, "digests"):
                self.check()
        self.write()
        lines = self.audit.read_text().splitlines(keepends=True)
        for change in ("", lines[1] * 2, lines[1].replace("  ", " ")):
            self.audit.write_text("".join([lines[0], change, *lines[2:]]))
            self.rehash()
            with self.subTest(change), self.assertRaisesRegex(ValueError, "digests"):
                self.check()

    def test_exact_qualified_targets(self):
        first, second = TARGETS.splitlines(keepends=True)
        for commands in ("", second, first * 2, second + first, first + second * 2,
                         TARGETS.replace("first", "ghost"), TARGETS.replace("Part.", ""),
                         TARGETS + "#eval 1\n", TARGETS.rstrip() + " -- suffix"):
            self.write(commands=commands)
            with self.subTest(commands), self.assertRaisesRegex(ValueError, "commands"):
                self.check()

    def test_unexpected_proof_features_and_hidden_declarations(self):
        for change in ("import Lean", "#eval 1", "axiom hidden : False", "example : True := by sorry",
                       "example : True := by native_decide", "run_cmd skip", "namespace Unclosed",
                       "theorem Demo.first : True := by trivial", "private theorem helper : True := by trivial",
                       "/- unclosed", 'def x := "theorem extra"', "theorem Demo.extra : True := by trivial"):
            self.write(SOURCE + change)
            with self.subTest(change), self.assertRaises(ValueError):
                self.check()

    def test_manifest_missing_extra_changed_duplicate_or_aliased(self):
        original = self.manifest.read_text()
        row = original.splitlines(keepends=True)[0]
        for changed in (original.removeprefix(row), original + row, original + row.replace("AUDIT.md", "draft"),
                        "0"*64 + original[64:], original + row.replace("new-note/", "other/../new-note/"),
                        original + row.replace("new-note/", "./new-note/"), original + "malformed\n"):
            self.manifest.write_text(changed)
            with self.subTest(changed), self.assertRaisesRegex(ValueError, "SHA256SUMS"):
                self.check()
        self.manifest.write_text(original)
        (self.folder / "paper.pdf").write_bytes(PDF)
        with self.assertRaisesRegex(ValueError, "SHA256SUMS"):
            self.check()

    def test_paths_and_inventory(self):
        for slug in ("", "./new-note", "../new-note", ".", "..", str(self.folder), "new-note/"):
            with self.subTest(slug), self.assertRaisesRegex(ValueError, "slug"):
                note.check(slug, self.root)
        hidden = self.folder / ".env"
        hidden.write_text("draft")
        self.rehash()
        with self.assertRaisesRegex(ValueError, "unlisted"):
            self.check()
        hidden.unlink()
        (self.folder / "paper.md").unlink()
        self.rehash()
        with self.assertRaisesRegex(ValueError, "missing"):
            self.check()

    def test_no_file_or_directory_links_or_fifo(self):
        for path in (self.manifest, self.folder / "Main.lean", self.folder, self.root):
            outside = path.rename(self.root.parent / "outside")
            path.symlink_to(outside)
            with self.subTest(path), self.assertRaises((OSError, ValueError)):
                self.check()
            path.unlink()
            outside.rename(path)
        path = self.folder / "paper.md"
        outside = self.root.parent / "outside"
        outside.hardlink_to(path)
        with self.assertRaisesRegex(ValueError, "hard links"):
            self.check()
        path.unlink()
        os.mkfifo(path)
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.check()

    def test_private_material_is_not_echoed(self):
        for name, payload in (("paper.md", b"/home/me/work"), ("AUDIT.md", b".lab/private"),
                              ("Main.lean", b"Bearer example-token"), ("paper.md", b"sk-" + b"x"*20),
                              ("paper.pdf", b"%PDF-1.7\nAPI_KEY=example\n%%EOF")):
            self.write()
            (self.folder / name).write_bytes(payload)
            self.rehash()
            with self.subTest(name), patch.object(note, "ROOT", self.root), redirect_stderr(StringIO()) as error:
                with self.assertRaises(SystemExit) as exit_code:
                    note.main(["new-note"])
                self.assertNotEqual(exit_code.exception.code, 0)
                self.assertIn("possible private data", error.getvalue())
                self.assertNotIn(payload, error.getvalue().encode())
            (self.folder / name).unlink()

    def test_reject_invalid_text_or_pdf(self):
        for name, payload in (("paper.md", b"\xff"), ("paper.md", b"\x00abc"),
                              ("paper.md", b"   "), ("paper.pdf", b"not a PDF")):
            self.write()
            (self.folder / name).write_bytes(payload)
            self.rehash()
            with self.subTest(name), self.assertRaises(ValueError):
                self.check()
