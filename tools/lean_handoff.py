"""Seal the resident verification queue before stopping the approved VM."""
import argparse
from datetime import datetime
import json
import os
import time

import cloud_trial as vm
import funding
from lab.store import digest, encode
from tools import lean_queue_deploy as queue, lean_queue_refill as refill
from tools.clock_agent_deploy import _bytes, _read, require


def path():
    return vm.ROOT / "lean-on-demand.json"


def switched():
    return os.path.lexists(path())


def save(file, row):
    funding.save(file, row)
    fd = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sealed(folder, now):
    """Re-read the entire historical ACK chain, including possible missing ACKs."""
    dest = folder / "lean-queue"
    status = queue.read(vm.ROOT, now)
    require(status["state"] == "done" and status["completed"] == status["total"]
            and status["failed"] == 0, "unresolved resident checks")
    record = queue._installation(folder, now)
    groups = refill._catalog(record["excluded"])
    remaining = refill._remaining(dest, record, groups, status, now)
    heart = _read(dest / "heartbeat.json")
    require(not heart["blocked"] and heart["head"], "resident consumer blocked")
    fingerprints = []
    for p in sorted((dest / "jobs").iterdir()):
        outcome = _read(p / "receipt.json")
        outcome.pop("at")  # A repeat frame can advance its observation time only.
        fingerprints.append((p.name, digest(encode(outcome))))
    summary = dict(lease=folder.name, instance=record["instance"], deployment=record["deployment"],
                   head=heart["head"], completed=status["completed"], receipts=digest(encode(fingerprints)))
    return summary, record, remaining


def _drain(context):
    folder, lease, job = context
    queue.old._guard(*context)
    record = queue._installation(folder, time.time())
    current = queue._identity(context, record["startup"])
    text = queue.old._serial(lease)
    now = time.time()
    queue._health(context, text, now, _read(folder / "lean-queue/boot.json")["requested"])
    queue.receive(folder, text, now)
    summary, _, _ = sealed(folder, now)
    head = folder / "lean-queue/jobs" / summary["head"]
    status = queue.read(vm.ROOT, now)
    require(status["fresh"] and status["active"] == status["queued"] == 0
            and current == _bytes(head / "order.json").decode()
            and now - _read(head / "receipt.json")["at"] <= queue.FRESH,
            "no fresh confirmation of the final order")
    return summary


def _status(lease, job):
    row = json.loads(vm._instance(lease, "describe", "--format=json(id,status,lastStopTimestamp)"))
    require(str(row["id"]) == job["instance_id"], "different VM")
    return row


def _local_ready():
    from tools import knowledge_feed, release_watch
    now = time.time()
    local = _read(knowledge_feed.OUTPUT)["sources"]
    require(set(local) == set(knowledge_feed.watch.SOURCES)
            and all(r["checked"] == r["success"] and 0 <= now-r["checked"] < 900
                    and r.get("origin") == "local" and r["status"] in (200, 304)
                    for r in local.values()), "local collectors not ready")
    release = release_watch.read(now)
    require(release.get("state") == "ok" and release.get("last_ok")
            and 0 <= now-release["last_ok"] <= 300,
            "local release check not ready")


def retire(*, stop=False):
    context = queue.old._lease()
    folder, lease, job = context
    with vm._lock(folder):
        if not switched():
            summary = _drain(context)
            if not stop:
                return dict(state="drained", completed=summary["completed"])
            _local_ready()
            now = time.time()
            require(queue._identity(context, queue._installation(folder, now)["startup"])
                    == _bytes(folder / "lean-queue/jobs" / summary["head"] / "order.json").decode())
            save(path(), dict(state="stopping", resident=summary, requested=time.time(), orders=[]))
            vm._instance(lease, "stop", timeout=240)
        switch = _read(path())
        require(switch["resident"] == sealed(folder, time.time())[0])
        machine = _status(lease, job)
        if (switch["state"] == "stopping" and stop and machine["status"] == "RUNNING"
                and time.time() - switch["requested"] > 240):
            # Recover a crash before stop. Verify the exact boot and all ACKs again.
            require(not switch["orders"] and _drain(context) == switch["resident"],
                    "changed queue during retirement")
            _local_ready()
            switch.update(requested=time.time())
            save(path(), switch)
            vm._instance(lease, "stop", timeout=240)
            machine = _status(lease, job)
        if switch["state"] == "stopping" and stop and machine["status"] == "TERMINATED":
            stamp = datetime.fromisoformat(machine["lastStopTimestamp"])
            require(stamp.utcoffset() is not None and switch["requested"] <= stamp.timestamp() <= time.time()+5)
            save(folder/"cpu-stopped.json", dict(instance=job["instance_id"], at=stamp.timestamp()))
            switch.update(state="retired", stopped=stamp.timestamp())
            save(path(), switch)
        return dict(state=switch["state"], provider=machine["status"],
                    completed=switch["resident"]["completed"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stop", action="store_true")
    print(json.dumps(retire(stop=parser.parse_args().stop)))
