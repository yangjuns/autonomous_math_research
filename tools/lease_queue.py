"""One durable SQLite queue per run. No task execution or network access."""

from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time
import weakref

# Independent capacities for a queue service. An API permit is a concurrency
# limit only. A caller must separately obtain a billing reservation and quota.
CAPACITY = dict(propose=30, formalize=20, statement_review=10, search=120,
                review=30, paper=20, publish=10, api=10_000)


def _deadline(now, ttl):
    if not math.isfinite(now) or not math.isfinite(now + ttl) or ttl <= 0:
        raise ValueError("invalid lease")
    return now + ttl


class Queue:
    def __init__(self, path: Path, run: str):
        if not isinstance(run, str) or not run:
            raise ValueError("missing run")
        self._path, self._run = path, run
        self._lock = threading.Lock()
        self._pid = None
        with self._transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS control(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), run TEXT NOT NULL,
                tail INTEGER NOT NULL, retries INTEGER NOT NULL, batches INTEGER NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO control VALUES(1, ?, 0, 0, 0)", (run,))
            if db.execute("SELECT run FROM control").fetchone()[0] != run:
                raise ValueError("queue belongs to another run")
            # One row survives the search -> review handoff. Its original insertion
            # order never changes, while turn records the FIFO position of each stage.
            db.execute("""CREATE TABLE IF NOT EXISTS tasks(
                pos INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, turn INTEGER NOT NULL,
                kind TEXT NOT NULL DEFAULT 'search', status TEXT NOT NULL DEFAULT 'ready',
                attempts INTEGER NOT NULL DEFAULT 0, seat INTEGER, token TEXT UNIQUE,
                expires REAL, payload TEXT, search_seat INTEGER, UNIQUE(kind, seat))""")
            if "search_seat" not in {c[1] for c in db.execute("PRAGMA table_info(tasks)")}:
                db.execute("ALTER TABLE tasks ADD COLUMN search_seat INTEGER")
            db.execute("CREATE INDEX IF NOT EXISTS fifo ON tasks(kind, status, turn)")
            db.execute("""CREATE TABLE IF NOT EXISTS permits(
                kind TEXT NOT NULL, seat INTEGER NOT NULL, token TEXT UNIQUE NOT NULL,
                expires REAL NOT NULL, PRIMARY KEY(kind, seat))""")
            # Registration outlives the permit. Import existing producer seats even
            # when their leases expired before this database was upgraded.
            db.execute("CREATE TABLE IF NOT EXISTS producer_registration(seat INTEGER PRIMARY KEY)")
            db.execute("""INSERT OR IGNORE INTO producer_registration
                SELECT seat FROM permits WHERE kind='propose'""")

    def acquire(self, kind, seat, now, ttl):
        """Reserve a numbered slot. A replacement fences the previous owner."""
        if (kind not in CAPACITY or kind in ("search", "review")
                or type(seat) is not int or not 0 <= seat < CAPACITY[kind]):
            raise ValueError("invalid pool seat")
        expires = _deadline(now, ttl)
        token = secrets.token_hex(24)
        with self._transaction() as db:
            changed = db.execute("""INSERT INTO permits VALUES(?,?,?,?)
                ON CONFLICT(kind,seat) DO UPDATE SET token=excluded.token,expires=excluded.expires
                WHERE permits.expires<=?""", (kind,seat,token,expires,now)).rowcount
            if changed and kind == "propose":
                db.execute("INSERT OR IGNORE INTO producer_registration VALUES(?)", (seat,))
        return token if changed else None

    def release(self, token):
        with self._transaction() as db:
            return db.execute("DELETE FROM permits WHERE token=?", (token,)).rowcount == 1

    def _connection(self):
        if self._pid != os.getpid():
            db = sqlite3.connect(self._path, timeout=15, isolation_level=None, check_same_thread=False)
            # SQLite can return BUSY immediately when two processes first enable WAL.
            for attempt in range(50):
                try:
                    db.execute("PRAGMA journal_mode=WAL").fetchone()
                    break
                except sqlite3.OperationalError as exc:
                    if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY or attempt == 49:
                        db.close()
                        raise
                    time.sleep(0.01)
            self._db, self._pid = db, os.getpid()
            weakref.finalize(self, db.close)
        return self._db

    @contextmanager
    def _transaction(self, *, write=True):
        with self._lock:
            db = self._connection()
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db

    def publish(self, ids: list[str], limit: int, *, producer=None, now=None) -> int:
        with self._transaction() as db:
            if producer is None:
                if db.execute("SELECT 1 FROM producer_registration LIMIT 1").fetchone():
                    raise PermissionError("producer lease required")
            else:
                stamp = time.time() if now is None else now
                if not math.isfinite(stamp) or not db.execute(
                        "SELECT 1 FROM permits WHERE kind='propose' AND token=? AND expires>?",
                        (producer, stamp)).fetchone():
                    raise PermissionError("invalid or expired producer lease")
            ready = db.execute("SELECT count(*) FROM tasks WHERE kind='search' AND status='ready'").fetchone()[0]
            if ready >= limit:
                return 0
            tail = db.execute("SELECT tail FROM control").fetchone()[0]
            added = 0
            for ident in ids:
                if not isinstance(ident, str) or not ident:
                    raise ValueError("missing task id")
                added += db.execute("INSERT OR IGNORE INTO tasks(id,turn) VALUES(?,?)",
                                    (ident, tail + added + 1)).rowcount
                if ready + added >= limit:
                    break
            if added:
                db.execute("UPDATE control SET tail=tail+?, batches=batches+1", (added,))
            return added

    def claim(self, kind: str, seat: int, now: float, ttl: float) -> dict | None:
        if (kind not in ("search", "review") or type(seat) is not int
                or not 0 <= seat < CAPACITY[kind]):
            raise ValueError("invalid seat")
        expires = _deadline(now, ttl)
        with self._transaction() as db:
            if db.execute("SELECT 1 FROM tasks WHERE kind=? AND seat=?", (kind, seat)).fetchone():
                return None
            item = db.execute("""SELECT id,attempts,payload FROM tasks
                WHERE kind=? AND status='ready' ORDER BY turn LIMIT 1""", (kind,)).fetchone()
            if item is None:
                return None
            ident, attempts, payload = item
            token = secrets.token_hex(24)
            db.execute("""UPDATE tasks SET status='leased', seat=?, token=?, expires=?,
                attempts=attempts+1 WHERE id=?""", (seat, token, expires, ident))
        return dict(id=ident, token=token, attempts=attempts + 1,
                    row=json.loads(payload) if kind == "review" else None)

    def _bound_row(self, db, token, row, now, stage=None):
        """Check under the same write lock as renewal or completion."""
        if (row.get("run", self._run) != self._run or not isinstance(row.get("id"), str)
                or not isinstance(token, str) or not math.isfinite(now)):
            return None
        lease = db.execute("""SELECT kind,seat,search_seat,payload FROM tasks
            WHERE token=? AND id=? AND status='leased' AND expires>?""",
            (token, row["id"], now)).fetchone()
        if lease is None:
            return None
        kind, seat, search_seat, payload = lease
        if (row.get("kind", kind) != kind or row.get("stage", kind) != kind
                or (row.get("state", kind) if stage is None else stage) != kind):
            return None
        if kind == "search":
            search_seat = seat
            if "review_seat" in row:
                return None
        else:
            # The review reuses the candidate receipt. Its seat identifies the
            # original search, while review_seat identifies the current reviewer.
            candidate = json.loads(payload)
            if search_seat is None:  # A candidate from before the schema upgrade.
                search_seat = candidate.get("seat")
            if "seat" in candidate and "seat" not in row:
                row = dict(row, seat=candidate["seat"])
            if "review_seat" in row and (type(row["review_seat"]) is not int or row["review_seat"] != seat):
                return None
        for field in ("seat", "search_seat"):
            if field in row and (type(row[field]) is not int or row[field] != search_seat):
                return None
        return row

    def progress(self, token: str, row: dict, now: float, ttl: float) -> bool:
        expires = _deadline(now, ttl)
        with self._transaction() as db:
            row = self._bound_row(db, token, row, now)
            if row is None:
                return False
            return db.execute("""UPDATE tasks SET expires=?,
                payload=CASE WHEN kind='search' THEN ? ELSE payload END
                WHERE token=?""", (expires, json.dumps(row, allow_nan=False), token)).rowcount == 1

    def finish(self, token: str, row: dict, now: float) -> bool:
        state = row.get("state")
        if state in ("verified", "rejected"):
            kind = "review"
        elif state in ("candidate", "exhausted", "failed", "interrupted"):
            kind = "search"
        else:
            return False
        with self._transaction() as db:
            row = self._bound_row(db, token, row, now, kind)
            if row is None:
                return False
            changed = db.execute("""UPDATE tasks SET payload=?, status='done',
                search_seat=CASE WHEN kind='search' THEN seat ELSE search_seat END,
                token=NULL, seat=NULL, expires=NULL
                WHERE token=?""", (json.dumps(row, allow_nan=False), token)).rowcount
            if changed and state == "candidate":
                db.execute("UPDATE control SET tail=tail+1")
                db.execute("""UPDATE tasks SET kind='review', status='ready', attempts=0,
                    turn=(SELECT tail FROM control) WHERE id=?""", (row["id"],))
            return changed == 1

    def recover(self, now: float, max_attempts: int = 3) -> int:
        """Return all expired leases handled, including those moved to dead letter."""
        if type(max_attempts) is not int or max_attempts < 1 or not math.isfinite(now):
            raise ValueError("invalid recovery policy")
        with self._transaction() as db:
            expired = db.execute("""SELECT pos,attempts FROM tasks
                WHERE expires<=? ORDER BY expires,turn""", (now,)).fetchall()
            tail = db.execute("SELECT tail FROM control").fetchone()[0]
            retries = 0
            for pos, attempts in expired:
                retry = attempts < max_attempts
                retries += retry
                db.execute("""UPDATE tasks SET token=NULL, seat=NULL, expires=NULL, status=?, turn=?,
                    payload=CASE WHEN kind='review' THEN payload END WHERE pos=?""",
                    ("ready" if retry else "dead", tail + retries, pos))
            if retries:
                db.execute("UPDATE control SET tail=tail+?, retries=retries+?", (retries, retries))
            return len(expired)

    def snapshot(self) -> dict:
        with self._transaction(write=False) as db:
            retries, batches = db.execute("SELECT retries,batches FROM control").fetchone()
            rows = db.execute("SELECT id,kind,status,payload FROM tasks ORDER BY pos").fetchall()
        result = dict(published=[], active=[], ended=[], ready=0, busy=0,
                      reviewing=0, dead=0, retries=retries, batches=batches)
        for ident, kind, status, payload in rows:
            result["published"].append(ident)
            result["dead"] += status == "dead"
            if kind == "review" or status == "done":
                result["ended"].append(json.loads(payload))
                result["reviewing"] += status in ("ready", "leased")
            elif status == "leased":
                result["busy"] += 1
                if payload is not None:
                    result["active"].append(json.loads(payload))
            elif status == "ready":
                result["ready"] += 1
        return result
