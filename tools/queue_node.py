"""VM-side offer queue. The controller alone reserves, executes and settles work."""
import base64
from contextlib import closing
import hashlib
import http.client
import json
import math
from pathlib import Path
import sqlite3
import time
import zlib


CONFIG = Path("/opt/institute-queue/config.json")
DATABASE = Path("/var/lib/institute-queue/queue.sqlite")
ATTRIBUTE = "/computeMetadata/v1/instance/attributes/queue-state"
MAX_BYTES = 65536
FIELDS = ("ready", "done", "reviewable", "reviewed")


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def metadata():
    # Only this instance attribute. No proxy, redirects or credential endpoints.
    with closing(http.client.HTTPConnection("metadata.google.internal", timeout=3)) as conn:
        conn.request("GET", ATTRIBUTE, headers={"Metadata-Flavor": "Google"})
        response = conn.getresponse()
        if response.status != 200 or response.getheader("Metadata-Flavor") != "Google":
            return None
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            return None
        return json.loads(data, object_pairs_hook=unique)


def packet(snapshot):
    raw = json.dumps(snapshot, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                     allow_nan=False).encode("ascii")
    payload = base64.b64encode(zlib.compress(raw)).decode("ascii")
    return "LAB_QUEUE_V1 " + hashlib.sha256(raw).hexdigest() + " " + payload


class Queue:
    def __init__(self, db, run, shard, expires):
        if (type(run) is not str or not run.strip() or len(run) > 256
                or type(shard) is not int or shard not in (0, 1)
                or type(expires) not in (float, int) or not math.isfinite(expires)):
            raise ValueError("invalid local configuration")
        self.db, self.run, self.shard, self.expires = db, run, shard, expires
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS control (
                id INTEGER PRIMARY KEY CHECK(id=1), run TEXT, shard INTEGER,
                expires REAL, revision INTEGER, stopped INTEGER)""")
            db.execute("""CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY, done INTEGER, reviewable INTEGER, reviewed INTEGER)""")
            db.execute("INSERT OR IGNORE INTO control VALUES(1,?,?,?,-1,0)", (run, shard, expires))
            if db.execute("SELECT run,shard,expires FROM control").fetchone() != (run, shard, expires):
                raise ValueError("queue belongs to another run, shard or lease")

    def accept(self, state):
        if (type(state) is not dict or set(state) != {"run", "revision", "stop", *FIELDS}
                or state["run"] != self.run or type(state["stop"]) is not bool
                or type(state["revision"]) is not int or not 0 <= state["revision"] < 2**63):
            return False
        sets = []
        for name in FIELDS:
            ids = state[name]
            if (type(ids) is not list or len(ids) > 120
                    or any(type(i) is not int or not 0 <= i < 120 for i in ids)
                    or len(set(ids)) != len(ids)):
                return False
            sets.append(set(ids))
        ready, done, reviewable, reviewed = sets
        if not reviewed <= reviewable <= done <= ready:
            return False
        rows = [(i, i in done, i in reviewable, i in reviewed)
                for i in sorted(ready) if (i // 4) % 2 == self.shard]
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            revision, stopped = db.execute("SELECT revision,stopped FROM control").fetchone()
            if stopped or state["revision"] <= revision:
                return False
            # A newer revision cannot revive a terminal task or un-authorize old IDs.
            for i, d, v, r in db.execute("SELECT id,done,reviewable,reviewed FROM tasks"):
                if i not in ready or (d and i not in done) or (v and i not in reviewable) or (r and i not in reviewed):
                    return False
            db.executemany("INSERT OR REPLACE INTO tasks VALUES(?,?,?,?)", rows)
            db.execute("UPDATE control SET revision=?,stopped=?", (state["revision"], state["stop"]))
        return True

    def snapshot(self, now):
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            if now >= self.expires:
                db.execute("UPDATE control SET stopped=1")
            revision, stopped = db.execute("SELECT revision,stopped FROM control").fetchone()
            result = dict(run=self.run, shard=self.shard, at=now, revision=revision,
                          producers=[], derive=[], verify=[], stopped=bool(stopped))
            if not stopped:
                result["producers"] = list(range(self.shard, 30, 2))
                result["verify"] = [i for i, in db.execute(
                    "SELECT id FROM tasks WHERE reviewable=1 AND reviewed=0 ORDER BY id LIMIT 15")]
                result["derive"] = [i for i, in db.execute(
                    "SELECT id FROM tasks WHERE done=0 ORDER BY id LIMIT 60")]
            return result


def serve(queue):
    while True:
        tick = time.monotonic()
        if time.time() < queue.expires:
            try:
                queue.accept(metadata())
            except (OSError, http.client.HTTPException, ValueError, RecursionError):
                pass  # Offer only the last committed revision on transient failures.
        now = time.time()
        frame = queue.snapshot(now)
        print(packet(frame), flush=True)
        if frame["stopped"]:
            return
        time.sleep(max(0, min(queue.expires - now, tick + 8 - time.monotonic())))


def main():
    config = json.loads(CONFIG.read_bytes(), object_pairs_hook=unique)
    DATABASE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(DATABASE)) as db:
        serve(Queue(db, config["run"], config["shard"], config["expires"]))


if __name__ == "__main__":
    main()
