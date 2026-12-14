import hashlib
import json
import os
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from . import history


def encode(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, allow_nan=False
    ).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Store:
    def __init__(self, root, clock=time.time):
        # Isolated scorers import the serialization helpers without the library.
        from . import library

        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.objects = self.root / "objects"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.db = sqlite3.connect(
            self.root / "lab.db", isolation_level=None, timeout=10
        )
        self.db.row_factory = sqlite3.Row
        self.sql = self.db.execute
        self.db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=FULL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS control(id INTEGER PRIMARY KEY, paused INTEGER);
        INSERT OR IGNORE INTO control VALUES(1,0);
        CREATE TABLE IF NOT EXISTS claims(
          id TEXT PRIMARY KEY, spec TEXT NOT NULL, current INTEGER DEFAULT 1,
          verdict TEXT DEFAULT 'open', validation TEXT DEFAULT 'unchecked', evidence TEXT);
        CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY, claim TEXT REFERENCES claims, spec TEXT, kind TEXT,
          input TEXT, state TEXT DEFAULT 'ready', created REAL, attempts INTEGER DEFAULT 0,
          token TEXT, expiry REAL, checkpoint TEXT, output TEXT, repeats INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS events(
          id INTEGER PRIMARY KEY, at REAL, job TEXT, action TEXT, detail TEXT);
        CREATE TABLE IF NOT EXISTS arguments(
          artifact TEXT PRIMARY KEY, claim TEXT REFERENCES claims, premises TEXT, active INTEGER);
        """)
        history.initialize(self)
        library.initialize(self)
        if self.sql("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("database integrity failure, restore a verified backup")

    @contextmanager
    def transaction(self):
        self.sql("BEGIN IMMEDIATE")
        try:
            yield
            self.sql("COMMIT")
        except BaseException:
            self.db.rollback()
            raise

    def put(self, value):
        data = encode(value)
        key = digest(data)
        path = self.objects / key
        if not path.exists():
            with tempfile.NamedTemporaryFile(dir=self.objects, delete=False) as tmp:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                pass
            finally:
                os.unlink(tmp.name)
            fd = os.open(self.objects, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        self.read(key)
        return key

    def read(self, key):
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("bad object ID")
        data = (self.objects / key).read_bytes()
        if digest(data) != key:
            raise RuntimeError(f"corrupt object {key}")
        return json.loads(data)

    def event(self, job, action, detail=None):
        self.sql(
            "INSERT INTO events(at,job,action,detail) VALUES(?,?,?,?)",
            (self.clock(), job, action, detail),
        )

    def pause(self, flag):
        with self.transaction():
            self.sql("UPDATE control SET paused=?", (int(flag),))
            self.event(None, "paused" if flag else "resumed")

    def freeze(self, name, spec):
        key = self.put(spec)
        self.sql("INSERT OR IGNORE INTO claims(id,spec) VALUES(?,?)", (name, key))
        if self.claim(name)["spec"] != key:
            raise ValueError("claim version is immutable")

    def claim(self, name):
        row = self.sql("SELECT * FROM claims WHERE id=?", (name,)).fetchone()
        if not row or not row["current"]:
            raise ValueError(f"missing or superseded version {name}")
        return row

    def enqueue(self, name, claim, kind, payload):
        args = (name, claim, self.claim(claim)["spec"], kind, self.put(payload))
        cur = self.sql(
            """INSERT OR IGNORE INTO jobs(id,claim,spec,kind,input,created)
                          VALUES(?,?,?,?,?,?)""",
            (*args, self.clock()),
        )
        if cur.rowcount:
            self.event(name, "queued", args[-1])
        elif (
            tuple(
                self.sql(
                    "SELECT id,claim,spec,kind,input FROM jobs WHERE id=?", (name,)
                ).fetchone()
            )
            != args
        ):
            raise ValueError("job ID reused with different inputs")

    def reopen(self, name, reason):
        with self.transaction():
            row = self.sql(
                "SELECT * FROM jobs WHERE id=? AND state='parked'", (name,)
            ).fetchone()
            if not row or not reason.strip():
                raise ValueError("requires a parked job and a reason to reopen")
            cp = self.read(row["checkpoint"])
            cp["next"] = reason
            key = self.put(cp)
            self.sql(
                "UPDATE jobs SET state='ready', repeats=0, checkpoint=? WHERE id=?",
                (key, name),
            )
            self.event(name, "reopened", key)

    def lease(self, seconds=900):
        with self.transaction():
            now = self.clock()
            for row in self.sql(
                "SELECT id,token,checkpoint FROM jobs WHERE state='running' AND expiry<=?",
                (now,),
            ).fetchall():
                self.sql(
                    "UPDATE jobs SET state='ready',token=NULL WHERE id=?", (row[0],)
                )
                for child in self.sql(
                    "SELECT attempt FROM history WHERE parent=? AND outcome='started'",
                    (row["token"],),
                ).fetchall():
                    history.outcome(self, child[0], "interrupted", row["checkpoint"])
                history.outcome(self, row["token"], "interrupted", row["checkpoint"])
                self.event(row[0], "recovered")
            if self.sql("SELECT paused FROM control").fetchone()[0]:
                return
            cfg = history.config(self)
            if (cfg["lease"] and cfg["expiry"] > now) or history.active_cohort(self, now):
                return
            if self.sql("SELECT 1 FROM jobs WHERE state='running'").fetchone():
                return
            row = self.sql("""SELECT j.id FROM jobs j JOIN claims c ON j.claim=c.id
                WHERE j.state='ready' AND c.current AND c.spec=j.spec
                ORDER BY j.kind IN ('review','replay') DESC, j.attempts,j.created,j.id LIMIT 1""").fetchone()
            if row:
                token = uuid4().hex
                self.sql(
                    """UPDATE jobs SET state='running', attempts=attempts+1,
                         expiry=?,token=? WHERE id=?""",
                    (now + seconds, token, row[0]),
                )
                j = self.sql("SELECT * FROM jobs WHERE id=?", (row[0],)).fetchone()
                history.start(
                    self,
                    j["id"],
                    j["kind"],
                    j["input"],
                    target=j["spec"],
                    token=token,
                    wait=now - j["created"],
                )
                self.event(row[0], "leased", token)
                return dict(
                    self.sql("SELECT * FROM jobs WHERE id=?", (row[0],)).fetchone()
                )

    def live(self, job):
        return self.sql(
            """SELECT j.* FROM jobs j JOIN claims c ON j.claim=c.id
            WHERE j.id=? AND j.token=? AND j.expiry>? AND j.state='running'
            AND c.current AND c.spec=j.spec""",
            (job["id"], job["token"], self.clock()),
        ).fetchone()

    def save(self, job, checkpoint, release=False, *, research=None):
        with self.transaction():
            row = self.live(job)
            if not row:
                return False
            if research:
                from . import library

                records = library.record(self, row["token"], row["claim"], **research)
                checkpoint = {**checkpoint, "tool_records": records}
            key = self.put(checkpoint)
            prev = self.read(row["checkpoint"]) if row["checkpoint"] else {}
            repeats = row["repeats"]
            state = "running"
            if release:
                history.outcome(
                    self, row["token"], checkpoint.get("status", "inconclusive"), key
                )
                repeats = repeats + 1 if prev.get("gap") == checkpoint["gap"] else 1
                state = "parked" if repeats >= 3 else "ready"
            self.sql(
                "UPDATE jobs SET checkpoint=?,state=?,repeats=? WHERE id=?",
                (key, state, repeats, row["id"]),
            )
            self.event(row["id"], state if release else "checkpoint", key)
            return True

    def finish(self, job, result, route):
        key = self.put(result)
        with self.transaction():
            row = self.live(job)
            if not row:
                return False
            route(self, dict(row), self.read(key), key)
            self.sql(
                "UPDATE jobs SET state='done',output=? WHERE id=?", (key, row["id"])
            )
            replay = row["kind"] == "replay"
            history.outcome(
                self,
                row["token"],
                "refuted" if replay else "success",
                key,
                "replayed witness" if replay else "unchecked",
            )
            self.event(row["id"], "completed", key)
            return True
