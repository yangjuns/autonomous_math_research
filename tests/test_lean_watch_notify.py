"""Inspect toast construction without starting PowerShell or showing a notification."""
import base64
import os
import subprocess
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from tools import lean_watch_notify as toast


class ToastTest(unittest.TestCase):
    def setUp(self):
        self.run_process = self.enterContext(patch.object(toast.subprocess, "run"))
        self.run_process.return_value.returncode = 0
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_fixed_local_messages_and_application(self):
        messages = {
            "passed": "Lean verified. Automatic VM creation and deletion confirmed.",
            "review": "Lean verification needs attention. Check the local report.",
            "released": "VM removed. The full automatic verification cycle was not confirmed.",
        }
        for event, message in messages.items():
            with self.subTest(event=event):
                self.assertTrue(toast.notify(event))
                args, opts = self.run_process.call_args
                command, = args
                self.assertEqual(command[0], "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
                self.assertIn("-NonInteractive", command)
                self.assertIn("-NoProfile", command)
                self.assertEqual(command[-2], "-EncodedCommand")
                self.assertFalse(opts.get("shell"))
                self.assertEqual(opts["env"]["WSL_INTEROP"], "/run/WSL/1_interop")
                self.assertLessEqual(opts["timeout"], 10)
                script = base64.b64decode(command[-1], validate=True).decode("utf-16le")
                self.assertIn(r"CreateToastNotifier('{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe')", script)
                self.assertNotIn(".Show(", toast._prepare(event))
                self.assertEqual(script, toast._prepare(event) + "$notifier.Show($toast)")
                xml = ElementTree.fromstring(script.split("$xml.LoadXml('")[1].split("')")[0])
                self.assertEqual([t.text for t in xml.findall("./visual/binding/text")],
                                 ["Lean verification", message, ".lab/cloud-trial/lean-demand/next-verification.json"])
        self.assertEqual(self.run_process.call_count, 3)

    def test_unknown_events_never_start_a_process(self):
        for event in ("", "passed' + command", "unknown", None):
            self.assertFalse(toast.notify(event))
        self.run_process.assert_not_called()

    def test_failure_is_nonfatal_and_existing_interop_is_preserved(self):
        os.environ["WSL_INTEROP"] = "/run/WSL/22_interop"
        self.run_process.return_value.returncode = 1
        self.assertFalse(toast.notify("review"))
        self.assertEqual(self.run_process.call_args.kwargs["env"]["WSL_INTEROP"], "/run/WSL/22_interop")
        for error in (FileNotFoundError(), PermissionError(), subprocess.TimeoutExpired("test", 10)):
            self.run_process.side_effect = error
            self.assertFalse(toast.notify("released"))
