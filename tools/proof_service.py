"""One role per process on the leased, isolated verification VM."""
import json
from pathlib import Path
import sys
import time

from tools import proof_pool_worker as lean
from tools.lease_queue import Queue
from tools.proof_tasks import Catalog

LOW, HIGH = 24, 72
TTL = 50
REVIEWS = 3
MODULES = ("proof_service", "proof_pool_worker", "lease_queue", "proof_tasks")


def source_hash(folder):
    return lean.ident(b"\x00".join((folder / (name + ".py")).read_bytes() for name in MODULES))


def cloud_catalog(config):
    def rows(jobs, run):
        result = []
        for task in jobs:
            row = json.loads((lean.ROOT / (task["id"] + ".json")).read_bytes())
            if row["id"] != task["id"] or row["run"] != run or row["state"] not in (
                "verified", "rejected", "failed", "interrupted", "exhausted"
            ):
                raise ValueError("unfinished earlier batch")
            result.append(row)
        return result

    parents = lean.discover(lean.SRC)
    first = rows(parents, config["whole_run"])
    second = rows(lean.next_jobs(parents, first), config["parent_run"])
    return Catalog(parents, first, second)


def stopped(config):
    return time.time() >= config["expires"] - 120 or (lean.ROOT / "STOP").exists()


def packet(config, db, catalog):
    """One consistent read. Unissued work and review claims never count as active."""
    snap = db.snapshot()
    tasks = catalog.tasks(snap["ended"])
    published = len(snap["published"])
    if not tasks.keys() >= set(snap["published"]):
        raise ValueError("unknown task in queue")
    stats = {key: snap[key] for key in ("ready", "busy", "reviewing", "dead", "retries", "batches")}
    now = time.time()
    stats.update(published=published, remaining=len(tasks)-published, review_slots=REVIEWS,
                 producer_at=now)
    drained = not any(stats[k] for k in ("remaining", "busy", "ready", "reviewing", "dead"))
    return dict(at=now, run=config["run"], drained=drained, pending=stats["ready"],
                active=snap["active"], queue=stats,
                ended=[{k:v for k,v in row.items() if k not in ("run","progress","group","lemma")}
                       for row in snap["ended"]])


def replenish(db, catalog, now):
    db.recover(now)
    snap = db.snapshot()
    if snap["ready"] >= LOW:
        return 0
    known = set(snap["published"])
    # Verified combinations take priority. Preserve round-robin order otherwise.
    items = catalog.tasks(snap["ended"])
    ids = [key for key in items if key not in known]
    ids.sort(key=lambda key: "requires" not in items[key])
    return db.publish(ids, HIGH) if ids else 0


def produce(config, db, catalog):
    tick = 0
    while not stopped(config):
        replenish(db, catalog, time.time())
        if time.monotonic() >= tick:
            event = packet(config, db, catalog)
            lean.broadcast(event)
            tick = time.monotonic() + (120 if event["drained"] else 6)
            if event["drained"]:
                time.sleep(30)
                continue
            if event["queue"]["dead"] >= 5 or sum(
                    r["state"] == "failed" for r in event["ended"]) >= 5:
                (lean.ROOT / "STOP").touch()
                break
        time.sleep(0.6 if time.monotonic() >= tick - 6 else 15)


class Consumer(lean.Pool):
    """Reuse the pinned Lean engine. Only fenced SQLite commits are authoritative."""

    def __init__(self, config, db):
        super().__init__(config, [])
        self.db = db

    def record(self, row):
        # Never write a stale worker's output to an unfenced shared result file.
        pass

    def step(self, row, method):
        super().step(row, method)
        if not self.db.progress(self.token, row, time.time(), TTL):
            raise RuntimeError("lease expired")

    def handle(self, claim, seat, task):
        self.token = claim["token"]
        self.by_id = {task["id"]: task}
        if claim["row"] is None:
            row = self.search(seat, task)
        else:
            row = claim["row"]
            self.review(row)
        self.closed.clear()
        return self.db.finish(self.token, row, time.time())


def consume(config, db, catalog, kind, seat):
    if kind not in ("search", "review") or not 0 <= seat < (lean.SEATS if kind == "search" else REVIEWS):
        raise ValueError("invalid role")
    worker = Consumer(config, db)
    backoff = 0.1
    while not stopped(config):
        claim = db.claim(kind, seat, time.time(), TTL)
        if not claim:
            time.sleep(backoff)
            backoff = min(5, backoff * 1.6)
            continue
        backoff = 0.1
        task = catalog.base.get(claim["id"])
        if task is None:
            task = catalog.tasks(db.snapshot()["ended"])[claim["id"]]
        worker.handle(claim, seat, task)


def main(role):
    location = Path(__file__).resolve().parent
    cfg = json.loads((location.parent / "run.json").read_bytes())
    if Path.cwd() != lean.ROOT or cfg["bundle"] != source_hash(location):
        raise ValueError("unexpected deployment")
    if stopped(cfg):
        return
    catalog = cloud_catalog(cfg)
    if len(catalog.base) != cfg["count"]:
        raise ValueError("catalog mismatch")
    db = Queue(lean.ROOT / ("queue-" + cfg["run"] + ".sqlite"), cfg["run"])
    if role == "producer":
        produce(cfg, db, catalog)
    else:
        kind, seat = role.split("-")
        consume(cfg, db, catalog, kind, int(seat))


if __name__ == "__main__":
    main(sys.argv[1])
