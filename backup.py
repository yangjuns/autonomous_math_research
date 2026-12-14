"""Online SQLite capture and independent encrypted replication for the math lab."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import tarfile
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path

from lab import replay

CONFIG = Path.home() / ".config/math-research"
STATE = Path.home() / ".local/share/math-research"
TAG = "math-lab-v1"
HASH = re.compile("[0-9a-f]{64}")
SECRET = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|AIza[\w-]{33}|sk-[\w-]{25,}|ya29\."
    rb'|"(?:api_key|private_key|refresh_token|client_secret|access_token)"\s*:\s*"[^"]+"',
    re.IGNORECASE,
)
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


def files(root):
    # Path.rglob can silently omit unreadable directories.
    for path in root.iterdir():
        mode = path.lstat().st_mode
        if stat.S_ISDIR(mode):
            if path.name != "__pycache__":
                yield from files(path)
        elif stat.S_ISREG(mode):
            yield path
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


def inventory(root):
    result = {}
    for path in files(root):
        data = stable_bytes(path)
        rel = str(path.relative_to(root))
        if path.parent.name == "objects":
            require(sha(data) == path.name, f"bad object {rel}")
            json.loads(data)
        require(not SECRET.search(data), f"possible credential in {rel}")
        if path.name == "controller.tgz":
            with tarfile.open(path) as archive:
                for item in archive:
                    require(
                        item.isfile()
                        and not SECRET.search(archive.extractfile(item).read()),
                        "unsafe controller bundle",
                    )
        result[rel] = [len(data), sha(data)]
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
    for p in sorted(files(source)):
        if p.name == "lab.db":
            rel = p.relative_to(source)
            times[str(rel)] = time.time()
            copy_db(p, data / rel)
    require(times, "no lab databases")
    excluded = []
    for p in files(source):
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

    def restic(self, repo, *args, cwd=None):
        cmd = ["restic", "-r", repo, "-p", str(self.password), *args]
        result = subprocess.run(
            cmd, check=False, env=self.env, cwd=cwd, capture_output=True, timeout=300
        )
        if result.returncode:
            raise RuntimeError(
                f"restic {args[0]} failed ({result.returncode}): {result.stderr.decode(errors='replace')[-500:]}"
            )
        return result.stdout

    def snapshots(self, repo):
        items = json.loads(self.restic(repo, "snapshots", "--json", "--tag", TAG))
        result = {}
        for item in sorted(items, key=lambda row: row["time"]):
            (digest,) = [tag for tag in item["tags"] if HASH.fullmatch(tag)]
            result[digest] = item["id"]
        return result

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
            self.restic(repo, "restore", sid, "--target", tmp, "--verify", "--no-cache")
            manifest, count = verify(folder, digest)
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
        # Repository inventory is the durable queue. A crash before recording
        # confirmation will repeat verification, never silently drop a snapshot.
        local = self.snapshots(self.local)
        confirmed = load(self.state / "confirmed.json", {})
        current = load(self.state / "local.json", {})
        latest = current.get("digest")
        # Check GCS even during idle periods. A local rescan alone cannot prove
        # an old snapshot is still present in the configured remote repository.
        if not local:
            return
        if (
            local.keys() <= confirmed.keys()
            and latest in confirmed
            and confirmed[latest].get("covered", 0) >= current["covered"]
        ):
            return
        remote = self.snapshots(self.remote)
        if (
            latest in confirmed
            and latest in remote
            and confirmed[latest]["id"] == remote[latest]
        ):
            confirmed[latest]["covered"] = current["covered"]
            save(self.state / "confirmed.json", confirmed)
        pending = [
            key
            for key in reversed(local)
            if key not in confirmed or remote.get(key) != confirmed[key]["id"]
        ]
        if pending:
            for digest in pending:
                if digest not in remote:
                    self.recover(self.local, digest, local[digest])
                    self.restic(
                        self.remote,
                        "copy",
                        "--from-repo",
                        self.local,
                        "--from-password-file",
                        str(self.password),
                        local[digest],
                    )
                    remote = self.snapshots(self.remote)
                record = self.recover(self.remote, digest, remote[digest])
                if digest == latest:
                    record["covered"] = current["covered"]
                confirmed[digest] = record
                save(self.state / "confirmed.json", confirmed)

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
        remote = max(confirmed.values(), key=lambda r: r["captured"], default={})
        result = {"pending_latest": bool(record and record["digest"] not in confirmed)}
        for name, r in (("local", record), ("cloud", remote)):
            age = (
                int(time.time() - r.get("covered", r.get("captured", 0))) if r else None
            )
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
