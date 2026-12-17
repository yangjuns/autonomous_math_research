from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import check_preview as check


class Preview(unittest.TestCase):
    def test_recompile(self):
        result = check.check()
        self.assertEqual(result["theorems"][-1], "exactPreview")
        self.assertEqual(len(result["theorems"]), 15)
        self.assertFalse(result["final_proof"])

    def test_changed_horizon_or_missing_audits_fail_closed(self):
        raw = check.SOURCE.read_bytes().replace(b"G x < y", b"G x <= y")
        with patch.object(check, "SOURCE") as source, patch.object(check.isolate, "run") as run:
            source.read_bytes.return_value = raw
            with self.assertRaisesRegex(ValueError, "revision"):
                check.check()
            run.assert_not_called()
        with patch.object(check.isolate, "run", return_value=SimpleNamespace(returncode=0, stdout="")):
            with self.assertRaisesRegex(ValueError, "compilation"):
                check.check()
