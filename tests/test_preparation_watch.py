"""No live candidates, ledger, network or activation."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lab import shift
from lab.store import digest, encode
from tools import preparation_watch as watch


def candidate(name="private-next"):
    return dict(study=dict(name=name, title="private title", context="private JSON", basis="private basis",
                           questions=["private question " + name], cap=1_500_000_000),
                gates=[dict(evidence="private evidence", decision="private decision", stop="private stop")])


class PreparationWatch(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.folder = self.root / "docs" / "candidates"
        self.folder.mkdir(parents=True)
        self.enterContext(patch.object(watch, "ROOT", self.root))
        self.enterContext(patch.object(shift, "LAB", self.root / ".lab"))
        for target in ("socket.create_connection", "http.client.HTTPSConnection", "sqlite3.connect",
                       "lab.shift.active", "lab.shift.claim", "funding.save", "budget_policy.receipt",
                       "tools.separation.activate", "tools.separation.call", "tools.astra_access.read_key",
                       "tools.analysis_stream_transport._request", "subprocess.Popen"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def write(self, data):
        path = self.folder / (data["study"]["name"] + ".json")
        path.write_bytes(encode(data))
        return path

    def test_registered_filenames_and_unrelated_files_are_never_read(self):
        old = self.folder / (watch.agenda.CURRENT.name + ".json")
        old.write_bytes(b"private broken old request")
        (self.folder / "notes.md").write_bytes(b"private")
        (self.folder / "subdir").mkdir()
        (self.folder / "subdir" / "nested.json").write_bytes(encode(candidate("nested")))
        with patch.object(watch, "_check", side_effect=AssertionError("unexpected read")):
            self.assertEqual(watch.summary(1), dict(at=1, files=0, ready=0, invalid=0, items=[]))

    def test_preflight_every_time_counts_rejections_and_exports_no_text(self):
        good = candidate()
        self.write(good)
        self.write(dict(candidate("no-gates"), gates=[]))
        repeated = candidate("duplicate")
        repeated["study"]["questions"] = [watch.agenda.CURRENT.questions[0]]
        self.write(repeated)
        (self.folder / "mismatch.json").write_bytes(encode(candidate("other")))
        (self.folder / "broken.json").write_bytes(b'{"private":1,"private":2}')
        before = {p: p.read_bytes() for p in self.folder.iterdir()}
        with patch.object(watch.study_preflight, "preflight", wraps=watch.study_preflight.preflight) as run:
            first = watch.summary(1000)
            again = watch.summary(1120, first)
            self.assertEqual(run.call_count, 6)
        item = dict(digest=digest(encode(good)), questions=1, first_checked=1000)
        self.assertEqual(first, dict(at=1000, files=5, ready=1, invalid=4, items=[item]))
        self.assertEqual(again, dict(first, at=1120))
        self.assertNotIn("private", str(again))
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_history_tracks_content_including_gates_and_resets_after_absence(self):
        a, b = candidate("private-a"), candidate("private-b")
        self.write(a)
        other = self.write(b)
        first = watch.summary(1000)
        a["gates"][0]["evidence"] += " new evidence"
        self.write(a)
        second = watch.summary(1120, first)
        stamps = {item["digest"]: item["first_checked"] for item in second["items"]}
        self.assertEqual(stamps, {digest(encode(a)): 1120, digest(encode(b)): 1000})
        other.unlink()
        third = watch.summary(1240, second)
        self.write(b)
        fourth = watch.summary(1360, third)
        stamps = {item["digest"]: item["first_checked"] for item in fourth["items"]}
        self.assertEqual(stamps, {digest(encode(a)): 1120, digest(encode(b)): 1360})

    def test_gap_rollback_missing_and_untrusted_history_cannot_backdate(self):
        self.write(candidate())
        first = watch.summary(1000)
        for t, expected in ((1001, 1000), (1120, 1000), (1150, 1000), (1151, 1151), (999, 999)):
            self.assertEqual(watch.summary(t, first)["items"][0]["first_checked"], expected)
        self.assertEqual(watch.summary(240, watch.summary(119))["items"][0]["first_checked"], 240)
        item = first["items"][0]
        for previous in (None, {}, dict(first, at=False), dict(first, ready=True), dict(first, files=2),
                         dict(first, files=2, ready=2, items=[item, item]),
                         *(dict(first, items=[dict(item, **update)]) for update in (
                             dict(first_checked=-1), dict(first_checked=1001), dict(first_checked=float("nan")),
                             dict(digest="private"), dict(questions=2), dict(questions=True), dict(extra=1)))):
            with self.subTest(previous=previous):
                self.assertEqual(watch.summary(1120, previous)["items"][0]["first_checked"], 1120)

    def test_rejects_links_and_special_files_without_opening_them(self):
        target = self.root / "outside.json"
        target.write_bytes(encode(candidate("alias")))
        (self.folder / "alias.json").symlink_to(target)
        (self.folder / "hard.json").hardlink_to(target)
        (self.folder / "dir.json").mkdir()
        os.mkfifo(self.folder / "pipe.json")
        with patch("os.fdopen", side_effect=AssertionError("opened a forbidden file")):
            self.assertEqual(watch.summary(20), dict(at=20, files=4, ready=0, invalid=4, items=[]))
        self.folder.rename(self.root / "outside")
        self.assertIsNone(watch.summary(20))
        self.folder.symlink_to(self.root / "outside", target_is_directory=True)
        self.assertIsNone(watch.summary(20))
        self.folder.unlink()
        self.folder.mkdir()
        self.folder.parent.rename(self.root / "other")
        self.folder.parent.symlink_to(self.root / "other", target_is_directory=True)
        self.assertIsNone(watch.summary(20))

    def test_scan_never_reports_partial_or_uncertain_results(self):
        self.write(candidate())
        for now in (None, True, -1, float("inf"), float("nan"), 10**400):
            self.assertIsNone(watch.summary(now))
        for field in ("MAX_ENTRIES", "MAX_FILES", "MAX_BYTES"):
            with patch.object(watch, field, 0):
                self.assertIsNone(watch.summary(10))
        for problem in (PermissionError("private"), RuntimeError("private")):
            with patch.object(watch.study_preflight, "preflight", side_effect=problem):
                self.assertIsNone(watch.summary(10))
        report = watch.study_preflight.preflight(candidate())
        with patch.object(watch.study_preflight, "preflight", return_value=dict(report, candidate_sha256="private")):
            self.assertIsNone(watch.summary(10))

    def test_concurrent_edits_and_directory_changes_invalidate_the_cut(self):
        data = candidate()
        original = watch.study_preflight.preflight
        for action in ("edit", "replace", "add"):
            path = self.write(data)

            def during_check(value):
                changed = deepcopy(value)
                changed["study"]["basis"] += " edited"
                if action == "edit":
                    path.write_bytes(encode(changed))
                elif action == "replace":
                    self.write(candidate("replacement")).replace(path)
                else:
                    self.write(candidate("additional"))
                return original(value)

            with self.subTest(action=action), patch.object(watch.study_preflight, "preflight", during_check):
                self.assertIsNone(watch.summary(10))


if __name__ == "__main__":
    unittest.main()
