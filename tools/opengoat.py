"""Read-only external Lean sources. No checkout, build, admission or dispatch."""
import argparse
from contextlib import closing
import fcntl
from functools import lru_cache
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from urllib.parse import quote

from tools import provenance

ROOT = Path.home() / ".cache/math_research/opengoat"
URL = "https://github.com/open-goat/pequalnp-proofs"
PREFIX = "lean/PEqualNP/"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], timeout=600)


def sync(root=ROOT):
    root.mkdir(parents=True, exist_ok=True)
    repo = root / "upstream.git"
    with (root / "writer.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not repo.exists():
            git(root, "init", "--bare", repo)
        remote = git(repo, "ls-remote", "--exit-code", URL + ".git", "refs/heads/main").split()[0]
        local = git(repo, "for-each-ref", "--format=%(objectname)", "refs/opengoat/indexed").strip()
        if local == remote:
            return index(root, repo, local.decode())
        git(repo, "fetch", "--no-tags", "--depth=1", URL + ".git", "refs/heads/main")
        commit = git(repo, "rev-parse", "--verify", "FETCH_HEAD^{commit}").decode().strip()
        return index(root, repo, commit)


def files(repo, commit):
    for record in git(repo, "ls-tree", "-rz", commit, "--", PREFIX).split(b"\0"):
        if not record.endswith(b".lean"):
            continue
        header, path = record.decode().split("\t", 1)
        mode, kind, blob = header.split()
        if mode in ("100644", "100755") and kind == "blob":
            yield path, blob


def previews(repo, commit, paths):
    """Lexical hints only. The original source stays in Git."""
    for i in range(0, len(paths), 512):
        chunk = paths[i:i+512]
        process = subprocess.run(
            ["git", "-C", repo, "--literal-pathspecs", "grep", "--threads=1",
             "-z", "-I", "--no-textconv", "-E", "^(theorem|lemma) ", commit, "--", *chunk],
            stdout=subprocess.PIPE, timeout=120)
        if process.returncode not in (0, 1):
            process.check_returncode()
        hints = {}
        for line in process.stdout.split(b"\n"):
            if not line:
                continue
            key, text = line.decode().split("\0", 1)
            path = key.split(":", 1)[1]
            if path.startswith(PREFIX + "Outside/") and not text.startswith("theorem PEqualNP.Outside."):
                continue
            hints[path] = (hints.get(path, "") + text.partition(" := by")[0] + "\n")[:4096]
        for path in chunk:
            yield path, hints.get(path, "").strip()


def summary(db):
    revision, toolchain = db.execute("SELECT * FROM snapshot").fetchone()
    count, hints = db.execute("SELECT count(*),sum(preview!='') FROM source").fetchone()
    return provenance.tag(dict(revision=revision, toolchain=toolchain, files=count, preview_files=hints,
                               status="external_unreviewed"), origin="opengoat")


def index(root, repo, commit):
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("expected a pinned commit")
    with closing(sqlite3.connect(root / "sources.sqlite3")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS snapshot (revision TEXT PRIMARY KEY, toolchain TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS source (path TEXT PRIMARY KEY, blob TEXT, preview TEXT)")
        if db.execute("SELECT 1 FROM snapshot WHERE revision=?", (commit,)).fetchone():
            return summary(db)
        toolchain = git(repo, "show", commit + ":lean/lean-toolchain").decode().strip()
        entries = dict(files(repo, commit))
        if PREFIX+"Defs.lean" not in entries or not any(p.startswith(PREFIX+"Outside/") for p in entries):
            raise ValueError("unexpected repository layout")
        old = dict(db.execute("SELECT path,blob FROM source"))
        changed = [p for p in entries if old.get(p) != entries[p]]
        rows = [(p, entries[p], h) for p, h in previews(repo, commit, changed)]
        db.executemany("DELETE FROM source WHERE path=?", ((p,) for p in old.keys()-entries.keys()))
        db.executemany("INSERT OR REPLACE INTO source VALUES (?,?,?)", rows)
        db.execute("DELETE FROM snapshot")
        db.execute("INSERT INTO snapshot VALUES (?,?)", (commit, toolchain))
        git(repo, "update-ref", "refs/opengoat/indexed", commit)
        return summary(db)


@lru_cache(maxsize=2)
def _indexed_version(path, inode, modified_ns):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
        commit, count = db.execute(
            "SELECT revision, (SELECT COUNT(*) FROM source) FROM snapshot"
        ).fetchone()
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise ValueError("invalid revision")
    return provenance.tag(dict(commit=commit, files=count, at=modified_ns / 1e9,
                               url=f"{URL}/tree/{commit}"), origin="opengoat")


def dashboard_snapshot(root=ROOT):
    """Use local index metadata only. No fetch or preview scan on dashboard polls."""
    path = root / "sources.sqlite3"
    try:
        stat = path.stat()
        return _indexed_version(path, stat.st_ino, stat.st_mtime_ns).copy()
    except (OSError, sqlite3.Error, TypeError, ValueError):
        return None


def search(term, root=ROOT):
    if not term.strip() or len(term)>150 or "\0" in term:
        raise ValueError("invalid search")
    path = root / "sources.sqlite3"
    pending = provenance.tag(dict(status="not_ready", results=[]), origin="opengoat")
    if not path.is_file():
        return pending
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if (not db.execute("SELECT 1 FROM sqlite_master WHERE name='snapshot'").fetchone()
                or not db.execute("SELECT 1 FROM snapshot").fetchone()):
            return pending
        result = summary(db)
        result["results"] = [
            provenance.tag(dict(path=p, blob=b, preview=h,
                                url=f"{URL}/blob/{result['revision']}/{quote(p)}"), origin="opengoat")
            for p,b,h in db.execute("""
                SELECT path,blob,preview FROM source
                WHERE instr(lower(path), lower(?)) OR instr(lower(preview), lower(?))
                ORDER BY instr(lower(path),lower(?))=0, path LIMIT 30
            """, (term,term,term))]
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--sync", action="store_true")
    action.add_argument("--search")
    args = parser.parse_args()
    print(json.dumps(sync() if args.sync else search(args.search), ensure_ascii=False, indent=2))
