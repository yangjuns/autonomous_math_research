"""Online SQLite capture and independent encrypted replication for the math lab."""

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from contextlib import closing, contextmanager, suppress
from pathlib import Path

from lab import replay

CONFIG = Path.home() / ".config/math-research"
STATE = Path.home() / ".local/share/math-research"
TAG = "math-lab-v1"
# install_backup.py sets TimeoutStartSec=15min. Reserve time for the
# inventory, database checks and durable confirmation after a download.
SYNC_SECONDS = 15 * 60
REMOTE_RESTORE_SECONDS = 12 * 60
VERIFY_SECONDS = 60
COMMAND_SECONDS = 300
SYNC_PHASES = ("list_local", "list_remote", "copy", "restore_remote", "verify_remote", "local_recheck")
HASH = re.compile("[0-9a-f]{64}")
# Every rule starts with a literal ASCII prefix. The bytes regex uses ASCII
# case folding, so if none of the same literals occurs we can skip searching
# the rest of that file. Always apply the complete rule to the original bytes.
_SECRET_RULES = (
    (b"-----BEGIN ", rb"[A-Z ]*PRIVATE KEY-----"),
    (b"AIza", rb"[\w-]{33}"),
    (b"sk-", rb"[\w-]{25,}"),
    (b"ya29.", b""),
    *((b'"' + key + b'"', rb'\s*:\s*"[^"]+"')
      for key in (b"api_key", b"private_key", b"refresh_token", b"client_secret", b"access_token")),
)
SECRET = re.compile(b"|".join(re.escape(start) + tail for start, tail in _SECRET_RULES), re.IGNORECASE)
_SECRET_STARTS = tuple(start.lower() for start, _ in _SECRET_RULES)
# Only columns that refer to stored content. Operation IDs and verifier
# fingerprints are also digests, but have no corresponding object.
REFS = {
    "claims": "spec evidence",
    "jobs": "input spec checkpoint output",
    "arguments": "artifact",
    "model_calls": "inputs result",
    "research_steps": "plan record",
    "research_attempts": "plan",
    "research_checks": "result",
    "proof_checks": "artifact inputs receipt",
    "history": "inputs evidence target",
    "verifier_reports": "report",
    "math_tools": "version",
    "math_records": "record version",
    "director": "decision",
    "evaluations": "report",
    "packets": "draft evidence",
    "workflow": "owner",
    "proposals": "revision",
    "releases": "manifest",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sync_failure(exc):
    # Fixed labels only. Exception messages may contain private command arguments.
    if isinstance(exc, (subprocess.TimeoutExpired, TimeoutError)):
        return "timeout"
    if isinstance(exc, sqlite3.Error):
        return "database"
    if isinstance(exc, OSError):
        return "io"
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return "validation"
    if isinstance(exc, (RuntimeError, subprocess.SubprocessError)):
        return "operation"
    return "other"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(encode(data))
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def load(path, default=None):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return default


def covered_at(record):
    # Unchanged rescans can advance coverage without changing capture time.
    return record["covered"] if "covered" in record else record["captured"]


def latest_confirmed(records):
    return max(records.values(), key=covered_at, default={})


def verified_local(record, digest, sid):
    """Only the exact local snapshot already restored by capture may skip a repeat."""
    captured, verified = record.get("captured"), record.get("verified")
    covered = record.get("covered", captured)
    now = time.time()
    return (
        record.get("digest") == digest and record.get("id") == sid
        and isinstance(digest, str) and HASH.fullmatch(digest) is not None
        and isinstance(sid, str) and HASH.fullmatch(sid) is not None
        and all(type(t) in (int, float) for t in (captured, verified, covered))
        and 0 < captured <= verified <= now and captured <= covered <= now
    )


def files(root, *, office_dir=None):
    # Path.rglob can silently omit unreadable directories.
    for path in root.iterdir():
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            if path.name != "__pycache__":
                yield from files(path, office_dir=office_dir)
        elif stat.S_ISREG(mode):
            yield path
        elif (
            root == office_dir
            and stat.S_ISSOCK(mode)
            and re.fullmatch(r"\.math-office-[0-9a-f]{16}", path.name)
        ):
            # cloud_office.request uses a transient OpenSSH ControlPath.
            # Only live capture allows it. Restores reject all sockets.
            continue
        else:
            raise ValueError(f"unsafe path {path.relative_to(root)}")


def readonly(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
    db.execute("PRAGMA trusted_schema=OFF")
    return closing(db)


def copy_db(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with readonly(src) as source, closing(sqlite3.connect(dest)) as target:
        source.backup(target, pages=256)
        # Staged files must stand alone, including during read-only checks.
        target.execute("PRAGMA journal_mode=DELETE")


def check_db(path, replay_witnesses=False):
    def read(key):
        require(isinstance(key, str) and HASH.fullmatch(key), "bad object key")
        return json.loads((path.parent / "objects" / key).read_bytes())

    n = 0
    with readonly(path) as db:
        require(
            db.execute("pragma integrity_check").fetchall() == [("ok",)],
            "integrity failure",
        )
        require(
            db.execute("pragma foreign_key_check").fetchone() is None,
            "broken foreign key",
        )
        schema = db.execute(
            "select name,sql from sqlite_schema order by name"
        ).fetchall()
        tables = dict(schema)
        require({"claims", "control", "jobs"} <= tables.keys(), "unknown lab database")
        for table, columns in REFS.items():
            if table not in tables:
                continue
            names = {r[1] for r in db.execute(f"pragma table_info({table})")}
            for col in names.intersection(columns.split()):
                for (key,) in db.execute(
                    f"select distinct {col} from {table} where {col} is not null"
                ):
                    if isinstance(key, str) and HASH.fullmatch(key):
                        require(
                            (path.parent / "objects" / key).is_file(),
                            f"missing {table}.{col} {key}",
                        )
        if "research_steps" in tables:
            for plan, key in db.execute("select plan, record from research_steps"):
                for ref in read(plan).get("prefix", []):
                    read(ref)
                step = read(key)
                if step.get("proof"):
                    read(step["proof"])
                if step.get("witness"):
                    w = read(step["witness"])
                    if replay_witnesses:
                        replay.check(w["clauses"], w["tree"], w["fixed_through"])
                        n += 1
        if replay_witnesses:
            for (key,) in db.execute(
                "select evidence from claims where id='equality-4-v1' and validation='replayed witness'"
            ):
                w = read(key)
                replay.check(w["clauses"], w["tree"], w["bound"])
                n += 1
    return sha(encode(schema)), n


def stable_bytes(path):
    for _ in range(3):
        with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as f:
            before = os.fstat(f.fileno())
            data = f.read()
            after = path.lstat()
            if (
                os.path.samestat(before, after)
                and before.st_mtime_ns == after.st_mtime_ns
                and len(data) == after.st_size
            ):
                return data
    raise ValueError(f"unstable file {path.name}")


def has_secret(data):
    folded = data.lower()
    return any(start in folded for start in _SECRET_STARTS) and SECRET.search(data) is not None


def inventory(root):
    result = {}
    for path in files(root):
        data = stable_bytes(path)
        checksum = sha(data)
        rel = str(path.relative_to(root))
        if path.parent.name == "objects":
            require(checksum == path.name, f"bad object {rel}")
            json.loads(data)
        require(not has_secret(data), f"possible credential in {rel}")
        if path.name == "controller.tgz":
            with tarfile.open(path) as archive:
                for item in archive:
                    require(
                        item.isfile()
                        and not has_secret(archive.extractfile(item).read()),
                        "unsafe controller bundle",
                    )
        result[rel] = [len(data), checksum]
    return result


def revision():
    def git(*args):
        return (
            subprocess.check_output(
                ["git", *args], cwd=Path(__file__).parent, stderr=subprocess.DEVNULL
            )
            .decode()
            .strip()
        )

    try:
        return {
            "commit": git("rev-parse", "HEAD"),
            "dirty": bool(git("status", "--porcelain")),
        }
    except (OSError, subprocess.CalledProcessError):
        return None


def stage(source, folder, reviewed):
    data = folder / "data"
    data.mkdir()
    times = {}
    office_dir = source / "cloud-trial"
    for p in sorted(files(source, office_dir=office_dir)):
        if p.name == "lab.db":
            rel = p.relative_to(source)
            times[str(rel)] = time.time()
            copy_db(p, data / rel)
    require(times, "no lab databases")
    excluded = []
    for p in files(source, office_dir=office_dir):
        rel = p.relative_to(source)
        if p.name == "lab.db":
            require(str(rel) in times, "new database during capture")
            continue
        if p.name in ("lab.db-wal", "lab.db-shm", "lab.db-journal") or p.suffix in (
            ".lock",
            ".pyc",
        ):
            continue
        if p.parent.name == "objects":
            if p.name.startswith("tmp"):
                continue
            require(HASH.fullmatch(p.name), f"unexpected object {rel}")
        elif (
            any(part.startswith(".") for part in rel.parts)
            or re.search(
                r"credential|settings|password|secret|service.account|gcs.key|gcs\.json|token\.json",
                p.name,
                re.IGNORECASE,
            )
            or p.suffix in (".pem", ".key", ".env")
            or (
                p.suffix
                not in (".md", ".json", ".lean", ".txt", ".checkpoint", ".start")
                and str(rel) not in reviewed
            )
        ):
            excluded.append(str(rel))
            continue
        dest = data / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(stable_bytes(p))
    schemas = {rel: check_db(data / rel)[0] for rel in times}
    return {
        "version": 1,
        "revision": revision(),
        "times": times,
        "schemas": schemas,
        "files": inventory(data),
        "excluded": sorted(excluded),
    }


def verify(folder, digest):
    raw = (folder / "manifest.json").read_bytes()
    require(sha(raw) == digest, "manifest mismatch")
    manifest = json.loads(raw)
    data = folder / "data"
    require(
        manifest["version"] == 1 and data.is_dir() and not data.is_symlink(),
        "invalid snapshot",
    )
    actual = inventory(data)
    require(actual == manifest["files"], "restored inventory mismatch")
    roots = {rel for rel in actual if Path(rel).name == "lab.db"}
    require(
        roots and roots == manifest["schemas"].keys() == manifest["times"].keys(),
        "root mismatch",
    )
    count = 0
    for rel in roots:
        schema, n = check_db(data / rel, True)
        require(schema == manifest["schemas"][rel], "schema mismatch")
        count += n
    return manifest, count


class Backups:
    def __init__(self, config, state=STATE, password=CONFIG / "password"):
        self._timing = None
        self.state = state.resolve()
        self.source = Path(config["source"]).resolve()
        require(
            not (
                self.state.is_relative_to(self.source)
                or self.source.is_relative_to(self.state)
            ),
            "overlapping paths",
        )
        self.state.mkdir(mode=0o700, exist_ok=True, parents=True)
        self.local = str(self.state / "repo")
        self.remote = config["remote"]
        self.password = password.resolve()
        self.reviewed = set(config.get("reviewed", []))
        self.env = {"HOME": str(Path.home()), "PATH": os.environ["PATH"]}
        if self.remote.startswith("gs:"):
            self.env.update(
                GOOGLE_PROJECT_ID=config["project"],
                GOOGLE_APPLICATION_CREDENTIALS=config["credentials"],
            )

    def restic(self, repo, *args, cwd=None, timeout=None):
        cmd = ["restic", "-r", repo, "-p", str(self.password)]
        # Only downloads from GCS get the larger connection pool.
        if repo == self.remote and repo.startswith("gs:") and args[:1] == ("restore",):
            cmd.extend(["-o", "gs.connections=16"])
        cmd.extend(args)
        if timeout is None:
            timeout = (
                REMOTE_RESTORE_SECONDS
                if repo == self.remote and args[:1] == ("restore",)
                else COMMAND_SECONDS
            )
        result = subprocess.run(
            cmd, check=False, env=self.env, cwd=cwd, capture_output=True, timeout=timeout
        )
        if result.returncode:
            raise RuntimeError(
                f"restic {args[0]} failed ({result.returncode}): {result.stderr.decode(errors='replace')[-500:]}"
            )
        return result.stdout

    def snapshots(self, repo, *, timeout=COMMAND_SECONDS):
        if self._timing is not None and "remote_lists" in self._timing and repo == self.remote:
            self._timing["remote_lists"] += 1
        items = json.loads(self.restic(repo, "snapshots", "--json", "--tag", TAG, timeout=timeout))
        result = {}
        for item in sorted(items, key=lambda row: row["time"]):
            (digest,) = [tag for tag in item["tags"] if HASH.fullmatch(tag)]
            result[digest] = item["id"]
        return result

    @contextmanager
    def _measure(self, phase):
        timing = self._timing
        if timing is None or phase is None:
            yield
            return
        started = time.perf_counter()
        try:
            yield
        finally:
            timing[phase] += time.perf_counter() - started

    @contextmanager
    def _restore_cache(self, repo):
        # Even with an empty restore target, restic would normally share its
        # default cache with previous copies. A private, empty sibling per
        # invocation allows reuse only of data downloaded by this very restore.
        if self._timing is not None and repo == self.remote and repo.startswith("gs:"):
            marker = self.state / "sync-restore-pending"
            isolated = not marker.exists() and not (self.state / "sync.error").exists()
            self._timing["isolated_cache"] = isolated
            if isolated:
                # If the service is killed, the next actual restore must run
                # without caching, even after an intervening idle sync.
                save(marker, {"started": time.time()})
                with tempfile.TemporaryDirectory(dir=self.state) as cache:
                    yield ("--cache-dir", cache)
                return
        yield ("--no-cache",)

    def recover(self, repo, digest, sid, destination=None):
        if destination:
            destination = destination.absolute()
            require(
                not destination.resolve().is_relative_to(self.source),
                "restore outside live tree",
            )
            require(
                not destination.exists() and not destination.is_symlink(),
                "target already exists",
            )
        parent = destination.parent if destination else self.state
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            folder = Path(tmp)
            with self._measure("restore_remote" if repo == self.remote else None):
                with self._restore_cache(repo) as flags:
                    self.restic(repo, "restore", sid, "--target", tmp, "--verify", *flags)
            # A concurrent capture can finish while sync restores the same
            # local snapshot. Reuse its complete check only for that duplicate
            # local pass. Every remote restore runs the full verifier below.
            if (self._timing is not None and repo == self.local and repo != self.remote
                    and self.remote.startswith("gs:") and destination is None):
                fresh = load(self.state / "local.json", {})
                if verified_local(fresh, digest, sid):
                    self._timing.update(reused_local=True, joined_capture=True)
                    return fresh
            with self._measure("verify_remote" if repo == self.remote else None):
                manifest, count = verify(folder, digest)
            if self._timing is not None and repo == self.remote and repo.startswith("gs:"):
                (self.state / "sync-restore-pending").unlink(missing_ok=True)
            if destination:
                # Verification is byte-exact. Only afterwards set the operational
                # pause flag so stale leases and budgets cannot dispatch work.
                for rel in manifest["times"]:
                    with closing(sqlite3.connect(folder / "data" / rel)) as db, db:
                        require(
                            db.execute(
                                "update control set paused=1 where id=1"
                            ).rowcount
                            == 1,
                            "no pause control",
                        )
                (folder / "data").chmod(0o700)
                destination.mkdir(mode=0o700)
                os.replace(folder / "data", destination)
        return {
            "id": sid,
            "digest": digest,
            "files": len(manifest["files"]),
            "roots": len(manifest["times"]),
            "witnesses": count,
            "captured": min(manifest["times"].values()),
            "verified": time.time(),
        }

    def capture(self):
        previous = load(self.state / "local.json", {})
        with tempfile.TemporaryDirectory(dir=self.state) as tmp:
            folder = Path(tmp)
            manifest = stage(self.source, folder, self.reviewed)
            old = previous.get("inventory", {})
            missing = [
                rel
                for rel in old
                if rel not in manifest["files"]
                and (Path(rel).name == "lab.db" or Path(rel).parent.name == "objects")
            ]
            require(not missing, f"missing protected files {missing[:3]}")
            observed = min(manifest["times"].values())
            if (
                old == manifest["files"]
                and previous.get("excluded") == manifest["excluded"]
                and self.snapshots(self.local).get(previous["digest"]) == previous["id"]
            ):
                previous["covered"] = observed
                save(self.state / "local.json", previous)
                return
            raw = encode(manifest)
            digest = sha(raw)
            (folder / "manifest.json").write_bytes(raw)
            # A unique tag binds the snapshot to its exact manifest in either repo.
            self.restic(
                self.local,
                "backup",
                "--tag",
                TAG,
                "--tag",
                digest,
                "data",
                "manifest.json",
                cwd=folder,
            )
            sid = self.snapshots(self.local)[digest]
            record = self.recover(self.local, digest, sid)
            record.update(
                inventory=manifest["files"],
                excluded=manifest["excluded"],
                covered=observed,
            )
            save(self.state / "local.json", record)

    def sync(self):
        started = time.perf_counter()
        timing = dict.fromkeys(SYNC_PHASES, 0.0)
        timing.update(completed=0, reused_local=False)
        if self.remote.startswith("gs:"):
            timing.update(remote_lists=0, ok=False)
        self._timing = timing
        try:
            self._sync(timing)
            if "ok" in timing:
                timing["ok"] = True
        finally:
            self._timing = None
            # Emit only counters and durations, including on a failed phase.
            # Keep the existing stdout health JSON and backup result independent.
            for phase in SYNC_PHASES:
                timing[phase] = round(timing[phase], 3)
            timing["total"] = round(time.perf_counter() - started, 3)
            with suppress(OSError, ValueError):
                print("sync_timing", json.dumps(timing, separators=(",", ":")), file=sys.stderr, flush=True)

    def _copy(self, sid):
        with self._measure("copy"):
            self.restic(
                self.remote, "copy", "--from-repo", self.local,
                "--from-password-file", str(self.password), sid,
            )

    def _sync(self, timing):
        # Repository inventory is the durable queue. A crash before recording
        # confirmation will repeat verification, never silently drop a snapshot.
        deadline = time.monotonic() + SYNC_SECONDS
        last_start = deadline - REMOTE_RESTORE_SECONDS - VERIFY_SECONDS
        with self._measure("list_local"):
            local = self.snapshots(self.local)
        confirmed = load(self.state / "confirmed.json", {})
        current = load(self.state / "local.json", {})
        latest = current.get("digest")
        if self.remote.startswith("gs:") and not verified_local(current, latest, local.get(latest)):
            latest = None
        marker = self.state / "sync-copy-pending"
        # Check GCS even during idle periods. A local rescan alone cannot prove
        # an old snapshot is still present in the configured remote repository.
        if not local:
            timing["pending"] = 0
            return
        if (
            not marker.exists() and local.keys() <= confirmed.keys()
            and latest in confirmed
            and confirmed[latest].get("covered", 0) >= covered_at(current)
        ):
            timing["pending"] = 0
            return
        # For one newly verified generation, restic copy already examines the
        # destination. Use the *post*-copy inventory for the whole queue. On
        # interruption go back to listing first, even if copy returned no ID.
        copy_first = (
            self.remote.startswith("gs:") and bool(confirmed)
            and latest == next(reversed(local))
            and local.keys() - confirmed.keys() == {latest}
            and verified_local(current, latest, local[latest])
            and not any((self.state / name).exists() for name in
                        ("sync.error", "sync-restore-pending", marker.name))
            and time.monotonic() < last_start
        )
        # A list-first pass can also finish a copy or discover an older
        # missing cloud generation just before the time budget runs out.
        if self.remote.startswith("gs:") and not marker.exists():
            save(marker, {"started": time.time()})
        if copy_first:
            timing.update(copy_first=True, reused_local=True)
            self._copy(local[latest])
        with self._measure("list_remote"):
            remote = self.snapshots(self.remote)
        if copy_first:
            require(latest in remote and HASH.fullmatch(remote[latest]),
                    "copied snapshot missing from remote inventory")
        if (
            latest in confirmed
            and latest in remote
            and confirmed[latest]["id"] == remote[latest]
        ):
            confirmed[latest]["covered"] = covered_at(current)
            save(self.state / "confirmed.json", confirmed)
        pending = [
            key
            for key in reversed(local)
            if key not in confirmed or remote.get(key) != confirmed[key]["id"]
        ]
        timing["pending"] = len(pending)
        # Prefer the most recent fully captured snapshot, even if a new
        # restic backup appeared while the capture service was verifying it.
        pending.sort(key=lambda key: key != latest)
        for digest in pending:
            if time.monotonic() >= last_start:
                break
            if digest not in remote:
                if (verified_local(current, digest, local[digest])
                        or verified_local(load(self.state / "local.json", {}), digest, local[digest])):
                    timing["reused_local"] = True
                else:
                    with self._measure("local_recheck"):
                        self.recover(self.local, digest, local[digest])
                self._copy(local[digest])
                with self._measure("list_remote"):
                    remote = self.snapshots(self.remote)
                if time.monotonic() >= last_start:
                    break
            record = self.recover(self.remote, digest, remote[digest])
            if digest == latest:
                record["covered"] = covered_at(current)
            # A same-content rescan may have finished during the full restore.
            # Recheck remote presence *after* that scan before crediting it.
            fresh = load(self.state / "local.json", {})
            matched = verified_local(fresh, digest, local[digest])
            if matched and covered_at(fresh) == record.get("captured"):
                # Capture finished during sync. The exact capture time is
                # already authenticated by the freshly restored manifest.
                record.setdefault("covered", record["captured"])
            if matched and covered_at(fresh) > covered_at(record):
                # Leave time to persist the verified generation. A later sync
                # can extend unchanged coverage if this pass has no time left.
                remaining = deadline - time.monotonic() - 5
                if remaining > 0:
                    with self._measure("list_remote"):
                        remote = self.snapshots(self.remote, timeout=min(COMMAND_SECONDS, remaining))
                    require(remote.get(digest) == record["id"], "remote snapshot changed during verification")
                    record["covered"] = covered_at(fresh)
            confirmed[digest] = record
            save(self.state / "confirmed.json", confirmed)
            timing["completed"] += 1
        if self.remote.startswith("gs:") and timing["completed"] == len(pending):
            marker.unlink(missing_ok=True)

    def restore(self, repo, sid=None, dest=None):
        snapshots = self.snapshots(repo)
        if not sid:
            require(snapshots, "empty repository")
            sid = next(reversed(snapshots.values()))
        require(sid in snapshots.values(), "unknown snapshot")
        key = next(k for k, v in snapshots.items() if v == sid)
        return self.recover(repo, key, sid, dest)

    def retention_preview(self):
        """Select only confirmed pairs for review. Never delete repository data."""
        confirmed = load(self.state / "confirmed.json", {})
        pinned = {
            load(self.state / name, {}).get("digest")
            for name in ("drill.json", "local.json")
        }
        pinned.update(load(self.state / "pinned.json", []))
        pairs = self.snapshots(self.local)
        remote = self.snapshots(self.remote)
        seen_hours, seen_days = set(), set()
        candidates = []
        now = time.time()
        for digest, record in sorted(
            confirmed.items(), key=lambda p: p[1]["captured"], reverse=True
        ):
            if digest not in pairs or remote.get(digest) != record["id"]:
                continue
            when = record["captured"]
            age = now - when
            hour, day = int(when // 3600), int(when // 86400)
            keep = (
                digest in pinned
                or age < 86400
                or (age < 7 * 86400 and hour not in seen_hours)
                or (age < 30 * 86400 and day not in seen_days)
            )
            if not seen_days or keep:
                seen_hours.add(hour)
                seen_days.add(day)
            else:
                candidates.append(
                    {"digest": digest, "local": pairs[digest], "cloud": record["id"]}
                )
        return {"preview_only": True, "candidates": candidates}

    def status(self):
        record = load(self.state / "local.json", {})
        confirmed = load(self.state / "confirmed.json", {})
        remote = latest_confirmed(confirmed)
        result = {"pending_latest": bool(record and record["digest"] not in confirmed)}
        for name, r in (("local", record), ("cloud", remote)):
            age = math.floor(time.time() - covered_at(r)) if r else None
            health = (
                "missing"
                if age is None
                else "degraded"
                if age < 0 or age >= 600
                else "stale"
                if age >= 300
                else "ok"
            )
            result[name] = {
                k: v for k, v in r.items() if k not in ("inventory", "digest")
            }
            result[name].update(age_seconds=age, health=health)
        result["last_drill"] = load(self.state / "drill.json")
        result["errors"] = {p.stem: load(p) for p in self.state.glob("*.error")}
        for task in result["errors"]:
            target = "local" if task == "capture" else "cloud"
            result[target]["health"] = "error"
        return result


@contextmanager
def lock(state, name):
    with (state / (name + ".lock")).open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=CONFIG / "backup.json")
    parser.add_argument("--state", type=Path, default=STATE)
    parser.add_argument("--password", type=Path, default=CONFIG / "password")
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("capture", "sync", "drill", "status", "retention-preview"):
        sub.add_parser(cmd)
    for cmd in ("restore", "list"):
        p = sub.add_parser(cmd)
        p.add_argument("--local", action="store_true")
        if cmd == "restore":
            p.add_argument("destination", type=Path)
            p.add_argument("--id")
    args = parser.parse_args()
    try:
        _run(args, parser)
    except Exception as exc:
        if args.command == "sync":
            # Preserve failure status without sending a traceback to the journal.
            raise SystemExit("sync_failure " + sync_failure(exc)) from None
        raise


def _run(args, parser):
    config = load(args.config)
    if not config:
        parser.error("missing backup configuration")
    b = Backups(config, args.state, args.password)
    cmd = args.command
    if cmd in ("restore", "list"):
        repo = b.local if args.local else b.remote
        result = (
            b.snapshots(repo)
            if cmd == "list"
            else b.restore(repo, args.id, args.destination)
        )
    elif cmd == "retention-preview":
        result = b.retention_preview()
    elif cmd == "status":
        result = b.status()
    else:
        with lock(b.state, cmd):
            error = b.state / (cmd + ".error")
            try:
                if cmd == "drill":
                    save(b.state / "drill.json", b.restore(b.remote))
                elif cmd == "capture":
                    b.capture()
                else:
                    b.sync()
                error.unlink(missing_ok=True)
            except Exception as exc:
                save(error, {"at": time.time(), "reason": str(exc)[:600]})
                raise
        result = b.status()
    if cmd in ("capture", "sync", "drill"):
        print(json.dumps({name: result[name]["health"] for name in ("local", "cloud")}))
    else:
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
