"""Fail closed on changes to the proof or the axiom reports."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import check_sparse_witness as sparse


class SparseWitness(unittest.TestCase):
    def test_real_rebuild_in_isolation(self):
        result = sparse.check()
        self.assertEqual(len(result["conditional"]), 12)
        self.assertIn("logDiagonal", result["conditional"])
        self.assertFalse(result["final_proof"])

    def test_change_never_reaches_lean(self):
        altered = sparse.SOURCE.read_bytes().replace(b's < b n', b's <= b n')
        with patch.object(sparse, "SOURCE") as source, patch.object(sparse.isolate, "run") as run:
            source.read_bytes.return_value = altered
            with self.assertRaisesRegex(ValueError, "revision"):
                sparse.check()
            run.assert_not_called()

    def test_missing_report_is_not_success(self):
        with patch.object(sparse.isolate, "run", return_value=SimpleNamespace(returncode=0, stdout="")):
            with self.assertRaisesRegex(ValueError, "compilation mismatch"):
                sparse.check()
