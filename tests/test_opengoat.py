import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from tools import opengoat as og


class ExternalSources(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = self.root / "test"
        og.git(self.root, "init", "-q", self.repo)
        folder = self.repo / og.PREFIX
        (folder / "Outside").mkdir(parents=True)
        (folder / "Defs.lean").write_text("theorem helper : True := by trivial")
        (folder.parent / "lean-toolchain").write_text("test\n")
        self.file = folder / "Outside" / "L_demo.lean"
        self.file.write_text("theorem PEqualNP.Outside.L_demo : True := by sorry")
        (folder / "Alias.lean").symlink_to(self.file)
        self.rev = self.commit()

    def commit(self):
        og.git(self.repo, "add", ".")
        og.git(self.repo, "-c", "user.name=test", "-c", "user.email=test@example.org",
               "commit", "-qm", "fixture")
        return og.git(self.repo, "rev-parse", "HEAD").decode().strip()

    def test_source_only_and_refresh(self):
        self.assertIsNone(og.dashboard_snapshot(self.root))
        meta = og.index(self.root, self.repo, self.rev)
        summary = og.dashboard_snapshot(self.root)
        self.assertEqual(summary["url"], f"{og.URL}/tree/{self.rev}")
        self.assertEqual(summary["files"], 2)
        with patch.object(og.sqlite3, "connect", side_effect=AssertionError):
            self.assertEqual(og.dashboard_snapshot(self.root), summary)
        self.assertEqual(meta["files"], 2)
        self.assertEqual(meta["status"], "external_unreviewed")
        data = og.search("L_demo", self.root)
        self.assertIn(self.rev, data["results"][0]["url"])
        self.assertIn("True", data["results"][0]["preview"])
        with patch.object(og, "previews", side_effect=AssertionError):
            self.assertEqual(og.index(self.root, self.repo, self.rev), meta)
        self.file.rename(self.file.with_name("New.lean"))
        self.file.with_name("New.lean").write_text("theorem PEqualNP.Outside.New : False := by sorry")
        new = self.commit()
        og.index(self.root, self.repo, new)
        self.assertFalse(og.search("L_demo", self.root)["results"])
        self.assertEqual(og.search("False", self.root)["revision"], new)

    def test_bad_refresh_keeps_snapshot(self):
        og.index(self.root, self.repo, self.rev)
        self.file.unlink()
        with self.assertRaises(ValueError):
            og.index(self.root, self.repo, self.commit())
        self.assertEqual(og.search("helper", self.root)["revision"], self.rev)

    def test_first_sync_pending_and_explicit_query(self):
        from tools import theorem_graph
        self.assertEqual(og.search("helper", self.root)["status"], "not_ready")
        (self.root / "sources.sqlite3").touch()
        self.assertEqual(og.search("helper", self.root)["status"], "not_ready")
        og.index(self.root, self.repo, self.rev)
        result = og.search("helper", self.root)
        with patch.object(og, "search", return_value=result):
            self.assertEqual(theorem_graph.query({"external": ["helper"]}), result)
            with self.assertRaises(ValueError):
                theorem_graph.query({"q": ["a"], "external": ["a"]})

    def test_sync_reads_main_only_and_skips_unchanged_blobs(self):
        og.git(self.repo, "branch", "-M", "main")
        cache = self.root / "cache"
        # The fake remote is a local repository. No public requests or hooks.
        self.repo.rename(self.root / "test.git")
        self.repo = self.root / "test.git"
        self.file = self.repo / og.PREFIX / "Outside/L_demo.lean"
        with patch.object(og, "URL", (self.root / "test").as_uri()):
            initial = og.sync(cache)
            with patch.object(og, "previews", side_effect=AssertionError):
                self.assertEqual(og.sync(cache), initial)
            self.file.write_text("theorem PEqualNP.Outside.L_demo : NewGoal := by sorry")
            new = self.commit()
            with patch.object(og, "previews", wraps=og.previews) as extract:
                self.assertEqual(og.sync(cache)["revision"], new)
                self.assertEqual(extract.call_args.args[-1], [og.PREFIX+"Outside/L_demo.lean"])
            self.assertTrue(og.search("NewGoal", cache)["results"])
