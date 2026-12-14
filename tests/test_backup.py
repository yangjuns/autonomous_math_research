"""Recovery tests use temporary roots and two independent local repositories."""

import shutil
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import backup
from lab import pilot
from lab.store import Store


class BackupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.source = self.base / "live"
        self.config = {"source": str(self.source), "remote": str(self.base / "remote")}
        self.password = self.base / "password"
        self.password.write_text("temporary-test-only")
        self.b = backup.Backups(self.config, self.base / "state", self.password)
        self.s = Store(self.source)
        self.addCleanup(self.s.db.close)
        self.s.freeze("original", {"proof": "committed"})

    def stage(self):
        folder = Path(tempfile.mkdtemp(dir=self.base))
        manifest = backup.stage(self.source, folder, [])
        raw = backup.encode(manifest)
        (folder / "manifest.json").write_bytes(raw)
        return folder, backup.sha(raw)

    def test_online_backup_and_tamper(self):
        with self.s.transaction():
            self.s.freeze("unfinished", {"proof": "later"})
            folder, digest = self.stage()
        backup.verify(folder, digest)
        with backup.readonly(folder / "data/lab.db") as db:
            self.assertEqual(
                db.execute("select id from claims").fetchall(), [("original",)]
            )
        key = self.s.claim("original")["spec"]
        (folder / "data/objects" / key).write_bytes(b"wrong")
        with self.assertRaisesRegex(ValueError, "bad object"):
            backup.verify(folder, digest)
        (self.s.objects / key).unlink()
        with self.assertRaisesRegex(ValueError, "missing claims.spec"):
            self.stage()

    def test_no_credentials_or_links(self):
        for name in ["settings.json", "gcs.json", ".env", "new.log", "unknown.tar"]:
            (self.source / name).write_text("private")
        (self.source / "note.md").write_text("result")
        folder, _ = self.stage()
        self.assertEqual(
            set(backup.inventory(folder / "data")),
            {"lab.db", "note.md", "objects/" + self.s.claim("original")["spec"]},
        )
        (self.source / "note.md").write_text('{"api_key":"fake-test-key"}')
        with self.assertRaisesRegex(ValueError, "credential"):
            self.stage()
        (self.source / "note.md").unlink()
        (self.source / "note.md").symlink_to(self.password)
        with self.assertRaisesRegex(ValueError, "unsafe path"):
            self.stage()

    def test_retention_protects_latest_drill_pins_and_unconfirmed(self):
        confirmed = {str(i): {"id": str(i), "captured": i * 3600} for i in range(8)}
        backup.save(self.b.state / "confirmed.json", confirmed)
        backup.save(self.b.state / "drill.json", {"digest": "0"})
        backup.save(self.b.state / "pinned.json", ["1"])
        pairs = {str(i): str(i) for i in range(9)}
        with patch.object(self.b, "snapshots", return_value=pairs):
            preview = self.b.retention_preview()
        self.assertTrue(preview["preview_only"])
        self.assertEqual({p["digest"] for p in preview["candidates"]}, set("23456"))

    def test_nested_missing_witness(self):
        plan = self.s.put({"prefix": []})
        record = self.s.put({"witness": "0" * 64})
        self.s.sql("insert into research_steps values(?,1,'test',?)", (plan, record))
        with self.assertRaises(FileNotFoundError):
            self.stage()

    def test_no_overlapping_storage(self):
        with self.assertRaisesRegex(ValueError, "overlapping"):
            backup.Backups(self.config, self.source / "backups", self.password)
        with (
            backup.lock(self.b.state, "capture"),
            self.assertRaises(BlockingIOError),
            backup.lock(self.b.state, "capture"),
        ):
            self.fail("second writer")

    @unittest.skipUnless(
        shutil.which("restic"), "install restic to exercise encrypted restore"
    )
    def test_restore_from_remote_after_losing_source_and_state(self):
        b = self.b
        b.restic(b.local, "init")
        b.restic(
            b.remote,
            "init",
            "--from-repo",
            b.local,
            "--from-password-file",
            str(self.password),
            "--copy-chunker-params",
        )
        nested = Store(self.source / "trial")
        with closing(nested.db):
            pilot.seed(nested)
            for _ in range(4):
                self.assertTrue(pilot.step(nested))
            self.assertEqual(nested.claim(pilot.B)["verdict"], "refuted")
            nested.pause(True)
            pilot.report(nested)
        b.capture()
        before = b.status()["local"]
        self.assertEqual(before["witnesses"], 1)
        b.capture()
        self.assertEqual(len(b.snapshots(b.local)), 1)
        with (
            patch.object(b, "remote", str(self.base / "unavailable")),
            self.assertRaises(RuntimeError),
        ):
            b.sync()
        self.assertEqual(b.status()["cloud"]["health"], "missing")
        b.sync()
        first = b.status()["cloud"]["id"]
        (self.source / "result.md").write_text("second")
        b.capture()
        with (
            patch("backup.save", side_effect=OSError("interrupted confirmation")),
            self.assertRaises(OSError),
        ):
            b.sync()
        self.assertEqual(b.status()["cloud"]["id"], first)
        b.sync()
        self.assertEqual(len(b.snapshots(b.remote)), 2)
        self.assertNotEqual(b.status()["cloud"]["id"], first)
        with (
            patch("backup.stage", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            b.capture()
        with patch("backup.time.time", return_value=before["captured"] + 800):
            self.assertEqual(b.status()["cloud"]["health"], "degraded")
        shutil.rmtree(self.source / "trial")
        with self.assertRaisesRegex(ValueError, "missing protected"):
            b.capture()
        self.s.db.close()
        shutil.rmtree(self.source)
        shutil.rmtree(b.state)
        clean = backup.Backups(self.config, self.base / "clean", self.password)
        dest = self.base / "recovery"
        result = clean.restore(clean.remote, dest=dest)
        self.assertEqual((result["witnesses"], result["roots"]), (1, 2))
        self.assertEqual((dest / "result.md").read_text(), "second")
        for root in [dest, dest / "trial"]:
            with backup.readonly(root / "lab.db") as db:
                self.assertEqual(
                    db.execute("select paused from control").fetchone(), (1,)
                )
        s = Store(dest / "trial")
        with closing(s.db):
            self.assertEqual(s.claim(pilot.B)["verdict"], "refuted")
            self.assertIsNone(s.lease())
            (s.root / "note.md").unlink()
            pilot.report(s)
            self.assertIn("refuted", (s.root / "note.md").read_text())
        with self.assertRaisesRegex(ValueError, "target already exists"):
            clean.restore(clean.remote, dest=dest)
        prior = self.base / "prior"
        clean.restore(clean.remote, sid=first, dest=prior)
        self.assertFalse((prior / "result.md").exists())
        self.password.write_text("wrong")
        with self.assertRaises(RuntimeError):
            clean.restore(clean.remote, dest=self.base / "failed")
        self.assertFalse((self.base / "failed").exists())
