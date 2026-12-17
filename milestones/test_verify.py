"""Run with python3 -B -m unittest test_verify in the collection root."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from verify import LEGACY, check_report, discover, read_note, verify


class NoteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'lean-toolchain').write_text('leanprover/lean4:v4.19.0\n')
        for name in [*LEGACY, 'new']:
            self.folder = self.root / name
            self.folder.mkdir()
            self.note()

    def note(self, source='theorem Demo.valid : True := by trivial', target='Demo.valid'):
        (self.folder / 'Main.lean').write_text(source)
        (self.folder / 'paper.md').write_text('Example')
        checks = [f'{sha256((self.folder / name).read_bytes()).hexdigest()}  {name}'
                  for name in ('Main.lean', 'paper.md')]
        if target:
            checks.append(f'#print axioms {target}')
        (self.folder / 'AUDIT.md').write_text('\n'.join(checks))

    def test_discovery(self):
        self.assertIn(self.folder, discover(self.root))
        proof = self.folder / 'Main.lean'
        proof.unlink()
        with self.assertRaises(ValueError):
            discover(self.root)
        proof.symlink_to(self.root / 'sat/Main.lean')
        with self.assertRaises(ValueError):
            discover(self.root)

    def test_integrity(self):
        for file in ('paper.md', 'Main.lean'):
            self.note()
            (self.folder / file).write_text('changed')
            with self.assertRaises(ValueError):
                read_note(self.folder)
        for target in ('', 'Test.A\n#print axioms Test.A', 'Nat.succ #eval 1'):
            self.note(target=target)
            with self.assertRaises(ValueError):
                read_note(self.folder)
        for term in ('native_decide', 'sorry', 'admit', 'axiom'):
            self.note(source=term)
            with self.assertRaises(ValueError):
                read_note(self.folder)

    def test_reports(self):
        ok = "'Demo.valid' depends on axioms: [propext, Quot.sound]"
        check_report(['Demo.valid'], ok)
        for report in ('', ok + '\n' + ok, ok.replace('propext', 'sorryAx'),
                       ok.replace('valid', 'other'), 'warning'):
            with self.assertRaises(ValueError):
                check_report(['Demo.valid'], report)

    @unittest.skipUnless(shutil.which('lean'), 'needs Lean 4.19.0 on PATH')
    def test_fresh_module(self):
        lean = str(Path(shutil.which('lean')).absolute())
        self.assertIn('does not depend on any axioms', verify(self.folder, lean))
        self.note(target='Nat.zero_add')
        with self.assertRaises(subprocess.CalledProcessError):
            verify(self.folder, lean)
        self.note(source='def Demo.valid := 1')
        with self.assertRaises(subprocess.CalledProcessError):
            verify(self.folder, lean)
        self.note(source='import Lean\ntheorem Demo.valid : True := by trivial')
        with self.assertRaises(ValueError):
            verify(self.folder, lean)
        self.note(source='theorem Demo.valid (x : Nat) : True := by trivial')
        with self.assertRaises(subprocess.CalledProcessError):
            verify(self.folder, lean)
