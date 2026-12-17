"""Synthetic checker tests. No compiler, user namespaces, network or VM required."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import analysis_lean_worker as worker


SOURCE = "import Mathlib\ntheorem candidate (x : ℝ) : x = x := by\n  rfl\n"
EMPTY = "'candidate' does not depend on any axioms"


def message(text=EMPTY, line=6, column=0, severity="information"):
    return json.dumps(dict(fileName="<stdin>", severity=severity, data=text,
                           pos=dict(line=line, column=column))).encode() + b"\n"


class SafeGrammar(unittest.TestCase):
    def setUp(self):
        self.execute = self.enterContext(patch.object(worker.subprocess, "run", side_effect=AssertionError))

    def test_fixed_vocabulary_only(self):
        # Syntax fixtures are never executed. The validator cannot attest truth.
        for statement, steps in (
            ("(x : ℝ) : x = x", "rfl"),
            ("(f : ℝ → ℝ) (a b : ℝ) : (∫ x in a..b, f x) = 0", "simp"),
            ("(p : Polynomial ℝ) (x : ℝ) : p.eval x ≤ Real.sqrt (x ^ 2)", "positivity"),
            ("(p : Polynomial ℝ) : ∀ x : ℝ, Polynomial.eval x p ≥ 0", "intro x\n  norm_num"),
            ("(n : ℕ) : (∑ i ∈ Finset.range n, (i : ℝ)) ≥ 0", "norm_cast"),
            ("(x : ℝ)\n    (hx : 0 ≤ x) : x ≤ x + x", "linarith [hx]"),
            ("(x : ℝ) : 0 ≤ x ^ 2", "have h_sq : 0 ≤ x ^ 2 := by\n    positivity\n  exact h_sq"),
            ("(x : ℝ) : x ^ 2 = x * x", "have h := pow_two x\n  rw [h]"),
            ("(x : ℝ) : x = x ∧ x = x", "constructor\n  · rfl\n  · ring"),
            ("(x : ℝ) : 0 ≤ x ^ 2", "nlinarith [sq_nonneg x]"),
        ):
            source = "import Mathlib\n\ntheorem candidate " + statement + " := by\n  " + steps
            self.assertTrue(worker.validate(source), statement)
        self.execute.assert_not_called()

    def test_no_commands_escape_sequences_untrusted_names_or_combinators(self):
        for line in (
            "sorry", "admit", "exact sorryAx", "native_decide", "decide", "exact ofReduceBool",
            "exact Classical.choice", "run_tac pure ()", "exact by rfl", "exact IO.println",
            "exact Lean.Elab.Term", "exact Real.unknown", "apply candidate", "exact x.nope",
            "exact $(x)", "exact `(x)", "simp [x] -- pass", "rfl /- comment -/",
            "have h := by run_tac pure ()", "have h := by native_decide", "set_option pp.all true",
            "rfl; rfl", "rfl <;> rfl", "rfl\n  #eval 0", "rfl\n  theorem hidden : True := by",
            "rfl\naxiom other : True", "rfl\n  noncomputable section", "rfl\n  import Lean",
            "rfl\r\n  exact h", "rfl\u2028#check x", "rfl\u200b", "simp [«unsafe»]",
        ):
            source = SOURCE.replace("rfl", line)
            with self.subTest(line=line):
                self.assertFalse(worker.validate(source))
                result = worker.compile(source)
                self.assertEqual((result["reason"], result["builds"]), ("invalid_source", 0))
        self.execute.assert_not_called()

    def test_declaration_and_input_limits(self):
        for source in (None, b"", "\ud800", " ", SOURCE * 2, SOURCE + " " * worker.MAX_SOURCE,
                       SOURCE.replace("import Mathlib", "import Mathlib\nimport Lean"),
                       SOURCE.replace("Mathlib", "Init"), SOURCE.replace("candidate", "wrong"),
                       SOURCE.replace("x : ℝ", "run_tac : ℝ"), SOURCE.replace("x : ℝ", "x : IO Unit"),
                       SOURCE.replace("x = x", "x = (by sorry)"), SOURCE.replace("  rfl", "rfl"),
                       SOURCE.replace("x = x", "x = x\n#check x"), SOURCE.replace(":= by", ":= by rfl"),
                       SOURCE.replace("x = x", "x = x /-\n  -/"), SOURCE.replace("x = x", "x = (x")):
            self.assertFalse(worker.validate(source))
            self.assertFalse(worker.compile(source)["ok"])
        self.execute.assert_not_called()


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.proc = self.enterContext(patch.object(worker.subprocess, "run", side_effect=AssertionError))

    def test_never_fall_back_to_direct_execution(self):
        with patch.object(worker.pwd, "getpwnam", side_effect=KeyError):
            self.assertEqual(worker.compile(SOURCE)["reason"], "sandbox_unavailable")
        with patch.object(worker, "_command", side_effect=PermissionError("private path")):
            result = worker.compile(SOURCE)
            self.assertFalse(result["ok"])
            self.assertNotIn("private", str(result))
        self.proc.assert_not_called()

    def test_allowlisted_read_only_namespace_and_limits(self):
        account = SimpleNamespace(pw_uid=555, pw_gid=555)
        def attributes(path):
            if path == worker.WORK:
                return SimpleNamespace(st_uid=555, st_mode=0o40700)
            return SimpleNamespace(st_uid=0, st_mode=0o100755)
        self.enterContext(patch.object(worker.pwd, "getpwnam", return_value=account))
        for name in ("getuid", "geteuid", "getegid"):
            self.enterContext(patch.object(worker.os, name, return_value=555))
        self.enterContext(patch.object(worker.os, "getgroups", return_value=[555]))
        self.enterContext(patch.object(Path, "resolve", lambda path, **kwargs: path))
        self.enterContext(patch.object(Path, "stat", attributes))
        manifest = "/srv/analysis/mathlib/.lake/build/lib/lean"
        paths = self.enterContext(patch.object(Path, "read_text", return_value=manifest))
        args = worker._command(worker.WORK)
        for flag in ("--unshare-user", "--unshare-pid", "--unshare-net", "--disable-userns",
                     "--die-with-parent", "--clearenv", "--new-session", "--remount-ro", "--cap-drop",
                     "--cpu=60", "--as=12884901888", "--nproc=128", "--stdin", "--json"):
            self.assertIn(flag, args)
        for forbidden in ("--bind", "--share-net", "--proc", "--dev", "/usr", "/etc", str(worker.WORK)):
            self.assertNotIn(forbidden, args)
        for name in ("/tmp", manifest+"/../../../private", "/home/example"):
            paths.return_value = manifest + ":" + name
            with self.assertRaises(PermissionError):
                worker._command(worker.WORK)
        self.proc.assert_not_called()

    def test_two_clean_identical_runs_and_no_caller_environment(self):
        sandboxes = []
        def run(args, **options):
            self.assertEqual(args, ["sandbox"])
            self.assertTrue(options["close_fds"])
            self.assertEqual(options["env"], {})
            self.assertEqual(options["timeout"], 90)
            self.assertEqual(options["stderr"], subprocess.STDOUT)
            self.assertNotIn("shell", options)
            self.assertEqual(options["input"].count(b"#print axioms candidate"), 1)
            self.assertTrue(options["input"].endswith(b"#print axioms candidate\n"))
            sandboxes.append(options["cwd"])
            options["stdout"].write(message("'candidate' depends on axioms: [propext, Classical.choice, Quot.sound]"))
            return SimpleNamespace(returncode=0)
        self.proc.side_effect = run
        with tempfile.TemporaryDirectory() as root, patch.object(worker, "_command", return_value=["sandbox"]):
            result = worker.compile(SOURCE, root)
            self.assertEqual(list(Path(root).iterdir()), [])
        self.assertEqual(len(set(sandboxes)), 2)
        self.assertTrue(result["ok"])
        self.assertEqual(result["builds"], 2)
        self.assertEqual(result["axioms"], sorted(worker.ALLOWED))
        self.assertEqual(result["sha256"], hashlib.sha256(SOURCE.encode()).hexdigest())

    def test_bad_receipts_and_inconsistent_rebuild_fail_closed(self):
        with patch.object(worker, "_command", return_value=["sandbox"]):
            for bad in (
                (0, message("'candidate' depends on axioms: [sorryAx]")),
                (0, message("'candidate' depends on axioms: [Lean.ofReduceBool]")),
                (0, message("'candidate' depends on axioms: [custom]")),
                (0, message("'other' does not depend on any axioms")),
                (0, message(line=5)), (0, message()+message()), (1, message()),
                (0, message("declaration uses sorry", severity="warning")+message()),
                (0, b"X"*worker.MAX_LOG), (0, b""), (0, b"private host log"),
                (0, message("'candidate' depends on axioms: [propext]")),
            ):
                with patch.object(worker, "_build", side_effect=[(0, message()), bad]):
                    result = worker.compile(SOURCE)
                    self.assertFalse(result["ok"])
                    self.assertEqual(result["builds"], 1)
                    self.assertNotIn("private", str(result))

    def test_only_tag_and_source_coordinates_survive_errors(self):
        with patch.object(worker, "_command", return_value=["sandbox"]):
            log = message("type mismatch private token", 5, 7, "error")
            with patch.object(worker, "_build", return_value=(1, log)) as mock:
                result = worker.compile(SOURCE)
                self.assertEqual(result["diagnostic"], "type_mismatch 3:7")
                self.assertNotIn("private", str(result))
                self.assertEqual(mock.call_count, 1)
            with patch.object(worker, "_build", side_effect=subprocess.TimeoutExpired("private", 90)):
                result = worker.compile(SOURCE)
                self.assertEqual(result["reason"], "timeout")
                self.assertNotIn("private", str(result))
