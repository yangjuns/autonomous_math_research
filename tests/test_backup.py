"""Recovery tests use temporary roots and two independent local repositories."""

import io
import json
import re
import shutil
import socket
import tarfile
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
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

    def test_secret_filter_matches_original_rules_on_binary_and_mixed_case(self):
        original = re.compile(
            rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|AIza[\w-]{33}|sk-[\w-]{25,}|ya29\."
            rb'|"(?:api_key|private_key|refresh_token|client_secret|access_token)"\s*:\s*"[^"]+"',
            re.IGNORECASE,
        )
        examples = [
            b"-----BEGIN TEST PRIVATE KEY-----", b"-----BEGIN PRIVATE KEY-----",
            b"aiZA" + b"-" * 33, b"SK-" + b"_" * 25, b"Ya29.",
            *(b'"' + key + b'"\n:\t"example"' for key in
              (b"api_key", b"private_key", b"refresh_token", b"client_secret", b"access_token")),
        ]
        for token in examples:
            self.assertTrue(backup.has_secret(token))
            for case in (token, token.swapcase(), token.upper()):
                for stop in range(len(case) + 1):
                    data = b"\xff\x00" + case[:stop] + b"\x80"
                    self.assertEqual(backup.has_secret(data), original.search(data) is not None)
        for data in (bytes(range(256)), b"sk-short", b'"private_key":""',
                     b"ya29X", b"normal" * 5000, b"sk-x " * 500 + examples[-1]):
            self.assertEqual(backup.has_secret(data), original.search(data) is not None)

    def test_secret_filter_checks_decompressed_controller_members(self):
        archive = self.source / "controller.tgz"
        raw = b'{"CLIENT_SECRET" : "test-value"}'
        with tarfile.open(archive, "w:gz") as bundle:
            member = tarfile.TarInfo("sample.json")
            member.size = len(raw)
            bundle.addfile(member, io.BytesIO(raw))
        with self.assertRaisesRegex(ValueError, "unsafe controller bundle"):
            backup.inventory(self.source)

    def test_office_socket_only_skipped_during_live_capture(self):
        office = self.source / "cloud-trial"
        office.mkdir()
        name = ".math-office-0123456789abcdef"
        (office / "office.json").write_text('"test"')
        with socket.socket(socket.AF_UNIX) as control:
            control.bind(str(office / name))
            folder, digest = self.stage()
            manifest, _ = backup.verify(folder, digest)
            self.assertIn("cloud-trial/office.json", manifest["files"])
            self.assertFalse((folder / "data/cloud-trial" / name).exists())
            self.assertTrue((office / name).is_socket())
            with socket.socket(socket.AF_UNIX) as other:
                other.bind(str(folder / "data/cloud-trial" / name))
                with self.assertRaisesRegex(ValueError, "unsafe path"):
                    backup.verify(folder, digest)

    def test_office_socket_exception_is_narrow(self):
        office = self.source / "cloud-trial"
        office.mkdir()
        nested = self.source / "trial/cloud-trial"
        nested.mkdir(parents=True)
        name = ".math-office-0123456789abcdef"
        for path in [nested / name, office / (name + "0"), office / ".math-office-no"]:
            with self.subTest(path=path), socket.socket(socket.AF_UNIX) as other:
                other.bind(str(path))
                with self.assertRaisesRegex(ValueError, "unsafe path"):
                    self.stage()
                path.unlink()
        (office / name).symlink_to(self.password)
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

    def test_timeout_extension_only_for_remote_restore(self):
        b = self.b
        with patch("backup.subprocess.run") as run:
            run.return_value.returncode = 0
            for repo, command, seconds in (
                (b.remote, "restore", 720),
                (b.local, "restore", 300),
                (b.remote, "copy", 300),
                (b.remote, "snapshots", 300),
            ):
                b.restic(repo, command)
                self.assertEqual(run.call_args.kwargs["timeout"], seconds)

    def test_more_connections_only_for_gcs_restore(self):
        with patch.object(self.b, "remote", "gs:fake:/repo"), patch("backup.subprocess.run") as run:
            run.return_value.returncode = 0
            for repo, command in ((self.b.local, "restore"), (self.b.remote, "copy"),
                                  (self.b.remote, "snapshots"), (self.b.remote, "restore")):
                self.b.restic(repo, command, "--no-cache", "--verify")
                argv = run.call_args.args[0]
                self.assertEqual("gs.connections=16" in argv, repo == self.b.remote and command == "restore")
                self.assertEqual(argv[-3:], [command, "--no-cache", "--verify"])

    def test_remote_sync_cache_starts_empty_per_restore_and_is_removed_on_failure(self):
        b = self.b
        b.remote = "gs:fake:/repo"
        b._timing = dict.fromkeys(backup.SYNC_PHASES, 0.)
        seen = []

        def restore(repo, command, sid, target, dest, flag, option, cache):
            self.assertEqual((repo, command, target, flag, option),
                             (b.remote, "restore", "--target", "--verify", "--cache-dir"))
            cache = Path(cache)
            self.assertEqual(cache.parent, b.state)
            self.assertNotEqual(cache, Path(dest))
            self.assertFalse(list(cache.iterdir()))
            self.assertEqual(cache.stat().st_mode & 0o077, 0)
            (cache / "private").touch()
            seen.append(cache)
            if len(seen) == 2:
                raise RuntimeError("download failed")

        def verify(folder, digest):
            self.assertFalse(seen[-1].exists())
            return dict(times={"lab.db": 1}, files={}), 0

        with patch.object(b, "restic", side_effect=restore), patch("backup.verify", side_effect=verify) as check:
            b.recover(b.remote, "digest", "id")
            self.assertFalse((b.state / "sync-restore-pending").exists())
            with self.assertRaisesRegex(RuntimeError, "download failed"):
                b.recover(b.remote, "digest", "id")
            self.assertEqual(check.call_count, 1)
            self.assertFalse(seen[-1].exists())
            self.assertNotEqual(*seen)
        self.assertTrue((b.state / "sync-restore-pending").is_file())
        with patch.object(b, "restic") as download, patch("backup.verify", side_effect=verify):
            b.recover(b.remote, "digest", "id")
            self.assertEqual(download.call_args.args[-2:], ("--verify", "--no-cache"))
        self.assertFalse((b.state / "sync-restore-pending").exists())
        (b.state / "sync.error").touch()
        with b._restore_cache(b.remote) as flags:
            self.assertEqual(flags, ("--no-cache",))
        (b.state / "sync.error").unlink()
        with b._restore_cache(b.local) as flags:
            self.assertEqual(flags, ("--no-cache",))
        b._timing = None
        with b._restore_cache(b.remote) as flags:
            self.assertEqual(flags, ("--no-cache",))

    def test_missing_config_is_a_cli_error(self):
        for command in ("sync", "status"):
            log = io.StringIO()
            with patch("sys.argv", ["backup.py", "--config", str(self.b.state / "missing"), command]), \
                    redirect_stderr(log), self.assertRaises(SystemExit) as caught:
                backup.main()
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("missing backup configuration", log.getvalue())

    def test_remote_verification_failure_never_confirms_cached_data(self):
        b = self.b
        b.remote = "gs:fake:/repo"
        marker = b.state / "sync-restore-pending"
        for failure in (OSError("disk full"), ValueError("bad object"), TimeoutError()):
            with self.subTest(failure=failure), patch.object(b, "snapshots", return_value={"key": "id"}), \
                    patch.object(b, "restic") as download, patch("backup.verify", side_effect=failure), \
                    redirect_stderr(io.StringIO()), self.assertRaises(type(failure)):
                b.sync()
            self.assertTrue(marker.exists())
            self.assertFalse((b.state / "confirmed.json").exists())
            self.assertEqual(download.call_count, 1)
        self.assertEqual(download.call_args.args[-1], "--no-cache")

    def test_sync_latest_first_and_defer_after_slow_restore(self):
        b = self.b
        backup.save(b.state / "local.json", {"digest": "latest", "covered": 90})
        snapshots = {"latest": "current", "prior": "old"}
        now = 0

        def recover(repo, digest, sid):
            nonlocal now
            self.assertEqual(repo, b.remote)
            now += 400
            return {"id": sid}

        with (
            patch.object(b, "snapshots", return_value=snapshots),
            patch.object(b, "recover", side_effect=recover) as restore,
            patch("backup.time.monotonic", side_effect=lambda: now),
        ):
            b.sync()
            restore.assert_called_once_with(b.remote, "latest", "current")
            self.assertEqual(
                backup.load(b.state / "confirmed.json"),
                {"latest": {"id": "current", "covered": 90}},
            )
            b.sync()
            restore.assert_called_with(b.remote, "prior", "old")
            self.assertEqual(set(backup.load(b.state / "confirmed.json")), set(snapshots))

    def test_sync_timing_separates_remote_phases_and_accumulates_generations(self):
        b = self.b
        digest = "a" * 64
        local, remote = {digest: "b"*64, "prior": "other-id"}, {}
        backup.save(b.state / "local.json", dict(
            digest=digest, id=local[digest], captured=70, verified=80, covered=90))
        now = 0

        def snapshots(repo):
            nonlocal now
            now += 1 if repo == b.local else 2
            return (local if repo == b.local else remote).copy()

        def restic(repo, command, *args):
            nonlocal now
            if command == "copy":
                now += 3
                key = next(k for k in local if local[k] == args[-1])
                remote[key] = "private-snapshot-" + key
            else:
                self.assertEqual(command, "restore")
                now += 4 if repo == b.remote else 7

        def verify(folder, key):
            nonlocal now
            now += 5
            return dict(times={"lab.db": 70}, files={}), 0

        with (
            patch.object(b, "snapshots", side_effect=snapshots),
            patch.object(b, "restic", side_effect=restic),
            patch("backup.verify", side_effect=verify),
            patch("backup.time.perf_counter", side_effect=lambda: now),
            redirect_stderr(io.StringIO()) as journal,
            redirect_stdout(io.StringIO()) as stdout,
        ):
            b.sync()
            b.sync()  # An idle pass must not inherit the previous timings.
            b.restore(b.remote)
        self.assertEqual(stdout.getvalue(), "")
        lines = journal.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all(line.startswith("sync_timing ") for line in lines))
        first, idle = [json.loads(line.split(" ", 1)[1]) for line in lines]
        self.assertEqual(first, dict(list_local=1, list_remote=6, copy=6, restore_remote=8,
                                     verify_remote=10, local_recheck=12, total=43,
                                     pending=2, reused_local=True, completed=2))
        self.assertEqual(idle, dict(list_local=1, list_remote=0, copy=0, restore_remote=0,
                                    verify_remote=0, local_recheck=0, total=1,
                                    pending=0, reused_local=False, completed=0))

    def test_sync_timing_redacts_failure_and_counts_only_saved_confirmations(self):
        b = self.b
        failure = OSError("private failure /path/to/source")
        with (
            patch.object(b, "snapshots", side_effect=failure),
            patch("backup.time.perf_counter", side_effect=[0, 1, 3, 4]),
            redirect_stderr(io.StringIO()) as journal,
            self.assertRaises(OSError) as caught,
        ):
            b.sync()
        self.assertIs(caught.exception, failure)
        self.assertEqual(json.loads(journal.getvalue().removeprefix("sync_timing ")), dict(
            list_local=2, list_remote=0, copy=0, restore_remote=0, verify_remote=0,
            local_recheck=0, total=4, reused_local=False, completed=0))
        with (
            patch.object(b, "snapshots", return_value={"private-digest": "private-id"}),
            patch.object(b, "recover", return_value={"captured": 1}),
            patch("backup.save", side_effect=failure),
            redirect_stderr(io.StringIO()) as journal,
            self.assertRaises(OSError),
        ):
            b.sync()
        self.assertNotIn("private", journal.getvalue())
        row = json.loads(journal.getvalue().removeprefix("sync_timing "))
        self.assertEqual((row["pending"], row["completed"]), (1, 0))

    def test_sync_cli_failure_keeps_private_receipt_and_redacts_journal(self):
        config = self.base / "test.json"
        backup.save(config, self.config)
        command = ["backup.py", "--config", str(config), "--state", str(self.b.state),
                   "--password", str(self.password), "sync"]
        failure = backup.subprocess.TimeoutExpired(["private-command", "private-argument"], 12)
        with (
            patch.object(backup.sys, "argv", command),
            patch.object(backup.os, "umask"),
            patch.object(backup.Backups, "snapshots", side_effect=failure),
            redirect_stderr(io.StringIO()) as journal,
            redirect_stdout(io.StringIO()) as stdout,
            self.assertRaises(SystemExit) as caught,
        ):
            backup.main()
        self.assertEqual(caught.exception.code, "sync_failure timeout")
        self.assertTrue(caught.exception.__suppress_context__)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(len(journal.getvalue().splitlines()), 1)
        self.assertTrue(journal.getvalue().startswith("sync_timing "))
        self.assertNotIn("private", journal.getvalue())
        self.assertNotIn(str(self.base), journal.getvalue())
        self.assertEqual(self.b.status()["cloud"]["health"], "error")

    def test_slow_copy_leaves_remote_unconfirmed_until_verified(self):
        b = self.b
        backup.save(b.state / "local.json", {"digest": "latest", "covered": 90})
        local, remote = {"latest": "local-id"}, {"latest": "remote-id"}
        with (
            patch.object(b, "snapshots", side_effect=[local, {}, remote, local, remote]),
            patch.object(b, "recover", return_value={"id": "remote-id"}) as restore,
            patch.object(b, "restic") as run,
            patch("backup.time.monotonic", side_effect=[0, 1, 200, 300, 301]),
        ):
            b.sync()
            self.assertFalse((b.state / "confirmed.json").exists())
            restore.assert_called_once_with(b.local, "latest", "local-id")
            b.sync()
            restore.assert_called_with(b.remote, "latest", "remote-id")
            run.assert_called_once()
            self.assertEqual(backup.load(b.state / "confirmed.json")["latest"]["covered"], 90)

    def test_capture_verification_reused_but_cloud_bytes_always_checked(self):
        b = self.b
        indexes = {b.local: {}, b.remote: {}}
        stored = self.base / "snapshot"
        restores = []

        def simulate(repo, command, *args, cwd=None):
            if command == "backup":
                shutil.copytree(cwd, stored)
                indexes[b.local][args[3]] = "a" * 64
            elif command == "copy":
                self.assertEqual(args[-1], "a" * 64)
                indexes[b.remote][next(iter(indexes[b.local]))] = "b" * 64
            else:
                self.assertEqual(command, "restore")
                self.assertEqual(args[1], "--target")
                self.assertEqual(args[3:], ("--verify", "--no-cache"))
                shutil.copytree(stored, args[2], dirs_exist_ok=True)
                restores.append(repo)
                if repo == b.remote and restores.count(b.remote) == 1:
                    (Path(args[2]) / "data/lab.db").write_bytes(b"corrupt")

        with (
            patch("backup.revision", return_value=None),
            patch.object(b, "restic", side_effect=simulate),
            patch.object(b, "snapshots", side_effect=lambda repo: indexes[repo].copy()),
        ):
            b.capture()
            with self.assertRaisesRegex(ValueError, "restored inventory mismatch"):
                b.sync()
            self.assertFalse((b.state / "confirmed.json").exists())
            self.assertEqual(restores, [b.local, b.remote])
            b.sync()
            self.assertEqual(restores, [b.local, b.remote, b.remote])
            self.assertEqual(b.status()["cloud"]["id"], "b" * 64)

    def test_copy_without_exact_local_receipt_restores_locally(self):
        b = self.b
        digest = "a" * 64
        local, remote = {digest: "b" * 64}, {digest: "c" * 64}
        receipt = dict(digest=digest, id=local[digest], captured=70, covered=90, verified=80)
        for mismatch in (dict(id="d"*64), dict(digest="d"*64), dict(verified=None),
                         dict(verified=69), dict(verified=float("inf"))):
            with self.subTest(mismatch=mismatch):
                backup.save(b.state / "local.json", dict(receipt, **mismatch))
                backup.save(b.state / "confirmed.json", {})
                with (
                    patch.object(b, "snapshots", side_effect=[local, {}, remote]),
                    patch.object(b, "restic"),
                    patch.object(b, "recover", return_value=dict(id=remote[digest], captured=70)) as restore,
                ):
                    b.sync()
                self.assertEqual([c.args[0] for c in restore.call_args_list], [b.local, b.remote])

    def test_coverage_advances_only_after_matching_local_rescan_and_remote_recheck(self):
        b = self.b
        digest = "a" * 64
        local, remote = {digest: "b" * 64}, {digest: "c" * 64}
        receipt = dict(digest=digest, id=local[digest], captured=70, verified=80, covered=90)
        for change, recheck, expected in (
            (dict(covered=100), remote, 100),
            (dict(covered=100, digest="d"*64), None, 90),
            (dict(covered=100, id="d"*64), None, 90),
            (dict(covered=100), {}, None),
            (dict(covered=100), {digest: "d"*64}, None),
        ):
            with self.subTest(change=change, recheck=recheck):
                backup.save(b.state / "local.json", receipt)
                backup.save(b.state / "confirmed.json", {})

                def recover(repo, key, sid):
                    self.assertEqual((repo, key, sid), (b.remote, digest, remote[digest]))
                    backup.save(b.state / "local.json", dict(receipt, **change))
                    return dict(id=sid, digest=key, captured=70, verified=150)

                with (
                    patch.object(b, "snapshots", side_effect=[local, remote, recheck]) as listing,
                    patch.object(b, "recover", side_effect=recover),
                ):
                    if expected is None:
                        with self.assertRaisesRegex(ValueError, "remote snapshot changed"):
                            b.sync()
                        self.assertEqual(backup.load(b.state / "confirmed.json"), {})
                    else:
                        b.sync()
                        self.assertEqual(backup.load(b.state / "confirmed.json")[digest]["covered"], expected)
                    self.assertEqual(listing.call_count, 2 if recheck is None else 3)

    def test_cloud_health_uses_coverage_not_verification_or_capture_order(self):
        b = self.b
        backup.save(b.state / "confirmed.json", dict(
            first=dict(captured=10, covered=800, verified=20),
            second=dict(captured=200, verified=1000)))
        with patch("backup.time.time", return_value=1000):
            self.assertEqual(b.status()["cloud"]["age_seconds"], 200)
            self.assertEqual(b.status()["cloud"]["health"], "ok")
            backup.save(b.state / "drill.error", dict(at=999))
            self.assertEqual(b.status()["cloud"]["health"], "error")

    def test_recheck_time_cannot_displace_the_initial_confirmation(self):
        b = self.b
        digest = "a" * 64
        local, remote = {digest: "b" * 64}, {digest: "c" * 64}
        receipt = dict(digest=digest, id=local[digest], captured=70, verified=80, covered=90)

        def recover(repo, key, sid):
            backup.save(b.state / "local.json", dict(receipt, covered=100))
            return dict(id=sid, digest=key, captured=70, verified=150)

        for elapsed, expected in ((860, 100), (899, 90)):
            with self.subTest(elapsed=elapsed):
                backup.save(b.state / "local.json", receipt)
                backup.save(b.state / "confirmed.json", {})
                with (
                    patch.object(b, "snapshots", side_effect=[local, remote, remote]) as listing,
                    patch.object(b, "recover", side_effect=recover),
                    patch("backup.time.monotonic", side_effect=[0, 1, elapsed]),
                ):
                    b.sync()
                if expected == 100:
                    self.assertEqual(listing.call_args.kwargs["timeout"], 35)
                else:
                    self.assertEqual(listing.call_count, 2)
                self.assertEqual(backup.load(b.state / "confirmed.json")[digest]["covered"], expected)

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

    def _single_new_snapshot(self):
        b = self.b
        b.remote = "gs:fake:/repo"
        old, new = "a" * 64, "b" * 64
        local = {old: "c" * 64, new: "d" * 64}
        remote = {old: "e" * 64, new: "f" * 64}
        backup.save(b.state / "local.json", dict(
            digest=new, id=local[new], captured=70, verified=80, covered=90))
        backup.save(b.state / "confirmed.json", {old: dict(id=remote[old], captured=50)})
        return local, remote, old, new

    def test_single_gcs_copy_lists_once_then_restores_and_checks_older_generations(self):
        b = self.b
        local, remote, old, new = self._single_new_snapshot()
        events = []

        def inventory(repo):
            events.append(("list", repo))
            if repo == b.local:
                return local
            return {new: remote[new]} if len(events) == 3 else remote

        def restore(repo, key, sid):
            events.append(("restore", repo, key))
            return dict(id=sid, captured=70)

        with patch.object(b, "snapshots", side_effect=inventory), \
                patch.object(b, "recover", side_effect=restore), \
                patch.object(b, "_copy", side_effect=lambda sid: events.append(("copy", sid))):
            b.sync()
        self.assertEqual(events, [
            ("list", b.local), ("copy", local[new]), ("list", b.remote),
            ("restore", b.remote, new), ("restore", b.local, old),
            ("copy", local[old]), ("list", b.remote), ("restore", b.remote, old)])
        self.assertEqual(backup.load(b.state / "confirmed.json")[new]["id"], remote[new])
        self.assertFalse((b.state / "sync-copy-pending").exists())

    def test_gcs_copy_interruption_requires_inventory_and_fresh_restore(self):
        b = self.b
        for failure in ("copy", "missing", "restore", "deadline"):
            local, remote, old, new = self._single_new_snapshot()
            with self.subTest(failure=failure), \
                    patch.object(b, "snapshots", side_effect=[
                        local, {old: remote[old]} if failure == "missing" else remote]), \
                    patch.object(b, "_copy") as copy, patch.object(b, "recover") as restore:
                if failure == "copy":
                    copy.side_effect = TimeoutError
                if failure == "restore":
                    restore.side_effect = ValueError
                if failure == "deadline":
                    with patch("backup.time.monotonic", side_effect=[0, 1, 200]):
                        b.sync()
                    restore.assert_not_called()
                else:
                    with self.assertRaises((TimeoutError, ValueError)):
                        b.sync()
                copy.assert_called_once_with(local[new])
                self.assertTrue((b.state / "sync-copy-pending").exists())
                self.assertNotIn(new, backup.load(b.state / "confirmed.json"))
            with patch.object(b, "snapshots", side_effect=[local, remote]), \
                    patch.object(b, "_copy") as copy, \
                    patch.object(b, "recover", return_value=dict(id=remote[new], captured=70)) as restore:
                b.sync()
                copy.assert_not_called()
                restore.assert_called_once_with(b.remote, new, remote[new])
                self.assertFalse((b.state / "sync-copy-pending").exists())

    def test_finished_capture_only_replaces_the_parallel_local_check(self):
        b = self.b
        for outcome in ("exact", "wrong_snapshot", "invalid_time", "cloud_failure"):
            with self.subTest(outcome=outcome):
                local, remote, old, new = self._single_new_snapshot()
                receipt = backup.load(b.state / "local.json")
                receipt["covered"] = receipt["captured"]
                (b.state / "local.json").unlink()
                if outcome == "wrong_snapshot":
                    receipt.update(id=local[old], covered=95)
                if outcome == "invalid_time":
                    receipt.update(verified=60, covered=95)
                events = []

                def restore(repo, *args):
                    self.assertEqual(args[0], "restore")
                    self.assertIn("--verify", args)
                    events.append(repo)
                    if repo == b.local:
                        backup.save(b.state / "local.json", receipt)

                def check(folder, digest):
                    self.assertEqual(digest, new)
                    if events[-1] == b.remote and outcome == "cloud_failure":
                        raise ValueError("failed cloud check")
                    return dict(times={"lab.db": 70}, files={}), 0

                with patch.object(b, "snapshots", side_effect=[local, {old: remote[old]}, remote]), \
                        patch.object(b, "restic", side_effect=restore), patch.object(b, "_copy"), \
                        patch("backup.verify", side_effect=check) as verify, \
                        redirect_stderr(io.StringIO()) as journal:
                    if outcome == "cloud_failure":
                        with self.assertRaisesRegex(ValueError, "failed cloud check"):
                            b.sync()
                    else:
                        b.sync()
                row = json.loads(journal.getvalue().removeprefix("sync_timing "))
                self.assertEqual(events, [b.local, b.remote])
                exact = outcome in ("exact", "cloud_failure")
                self.assertEqual(row.get("joined_capture", False), exact)
                self.assertEqual(verify.call_count, 1 if exact else 2)
                self.assertEqual(new in backup.load(b.state / "confirmed.json"), outcome != "cloud_failure")
                if not exact:
                    with patch.object(b, "snapshots", side_effect=[local, remote]):
                        b.sync()
                    self.assertEqual(backup.covered_at(backup.load(b.state / "confirmed.json")[new]), 70)

    def test_gcs_failed_listing_counted_without_credit_or_private_details(self):
        b = self.b
        local, _, _, new = self._single_new_snapshot()
        listing = json.dumps([dict(id=sid, tags=[key], time="") for key, sid in local.items()])
        with patch.object(b, "restic", side_effect=[listing, RuntimeError("private")]), \
                patch.object(b, "_copy"), redirect_stderr(io.StringIO()) as journal, \
                self.assertRaises(RuntimeError):
            b.sync()
        self.assertNotIn("private", journal.getvalue())
        row = json.loads(journal.getvalue().removeprefix("sync_timing "))
        self.assertEqual((row["ok"], row["remote_lists"], row["completed"]), (False, 1, 0))
        self.assertNotIn(new, backup.load(b.state / "confirmed.json"))

    def test_sync_accepts_exact_capture_receipt_completed_during_inventory(self):
        b = self.b
        local, remote, old, new = self._single_new_snapshot()
        receipt = backup.load(b.state / "local.json")
        (b.state / "local.json").unlink()

        def inventory(repo):
            if repo == b.local:
                return local
            if not (b.state / "local.json").exists():
                backup.save(b.state / "local.json", receipt)
                return {old: remote[old]}
            return remote

        with patch.object(b, "snapshots", side_effect=inventory), patch.object(b, "_copy"), \
                patch.object(b, "recover", return_value=dict(id=remote[new], captured=70, covered=90)) as check:
            b.sync()
        check.assert_called_once_with(b.remote, new, remote[new])

    def test_gcs_list_first_copy_times_out_after_concurrent_capture(self):
        b = self.b
        local, remote, old, new = self._single_new_snapshot()
        receipt = backup.load(b.state / "local.json")
        (b.state / "local.json").unlink()

        with patch.object(b, "snapshots", side_effect=[local, {old: remote[old]}, remote, local, remote]), \
                patch.object(b, "_copy") as copy, patch.object(b, "recover") as check:
            copy.side_effect = lambda sid: backup.save(b.state / "local.json", receipt)
            with patch("backup.time.monotonic", side_effect=[0, 1, 200]):
                b.sync()
            self.assertNotIn(new, backup.load(b.state / "confirmed.json"))
            check.assert_called_once_with(b.local, new, local[new])
            check.return_value = dict(id=remote[new], captured=70)
            b.sync()
            copy.assert_called_once_with(local[new])
            check.assert_called_with(b.remote, new, remote[new])
        self.assertFalse((b.state / "sync-copy-pending").exists())

    def test_same_capture_completed_during_restore_avoids_next_idle_listing(self):
        b = self.b
        local, remote, old, new = self._single_new_snapshot()
        receipt = backup.load(b.state / "local.json")
        (b.state / "local.json").unlink()

        def restore(repo, key, sid):
            self.assertEqual((repo, key, sid), (b.remote, new, remote[new]))
            backup.save(b.state / "local.json", dict(receipt, covered=70))
            return dict(id=sid, captured=70)

        with patch.object(b, "snapshots", side_effect=[local, remote, local]) as listing, \
                patch.object(b, "recover", side_effect=restore):
            b.sync()
            b.sync()
            self.assertEqual(listing.call_count, 3)
            self.assertEqual(backup.load(b.state / "confirmed.json")[new]["covered"], 70)

    def test_gcs_deferred_old_repair_prevents_false_idle(self):
        b = self.b
        local, remote, old, new = self._single_new_snapshot()
        missing = {new: remote[new]}
        with patch.object(b, "snapshots", side_effect=[local, missing, local, missing, remote]), \
                patch.object(b, "_copy") as copy, patch.object(b, "recover") as check:
            check.side_effect = lambda repo, key, sid: dict(id=sid, captured=70)
            with patch("backup.time.monotonic", side_effect=[0, 1, 2, 400]):
                b.sync()
            self.assertTrue((b.state / "sync-copy-pending").exists())
            self.assertIn(new, backup.load(b.state / "confirmed.json"))
            b.sync()
            self.assertEqual([c.args[0] for c in copy.call_args_list], [local[new], local[old]])
            check.assert_called_with(b.remote, old, remote[old])
        self.assertFalse((b.state / "sync-copy-pending").exists())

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
