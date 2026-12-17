"""Scoped handoff of the existing 30-vCPU lease. No new VM, SSH, renewal or model calls.

python3 -B -m tools.clock_agent_deploy inspect
python3 -B -m tools.clock_agent_deploy install --reset-idle
python3 -B -m tools.clock_agent_deploy collect
python3 -B -m tools.clock_agent_deploy dispatch [index ...]
python3 -B -m tools.clock_agent_deploy collect

Only the first installation needs the idle reset. Each approved index can be
sent once. Default dispatch selects the entire reviewed catalog. A lost reply
is recovered with collect, never by dispatching a second time.
"""
import argparse
import ast
import base64
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import time
import zlib

import cloud_trial as vm
import funding
from lab import mission, shift
from lab.providers import integer, parse
from lab.store import digest, encode
from tools import clock_agent_worker as worker, clock_agent_status as status
from tools import lookahead_cloud as old, lookahead_worker, verification_sync as sync


# Pin the signed lease and its actual provider-issued instance, not just a reusable name.
LEASE = "abf7e0557aeea75204014566bb6293ac17ee72524c18e62215cd6b48891d221a"
JOB = "ce9fb34ef8a54a9d3f98621963dd2c7c178d8b7d58483b3418d4b739f549f8b0"
WORKER = "c71f3701d656abee751eada4135509cadeffd141ab3ea612450fde8ad5b776cd"
SOURCE = "a5c6100c9278eab24302714dc05b277c1a03443e3fe938cfbda078b356cc21c9"
PRIOR = "44073833eb38fa1381ac0a98d7690ed486d1cd50ebb619822de63db3ace90ce8"
TERMINATION = "2026-12-17T08:54:35.129883Z"
TEMPLATE = vm.BASE / "deploy/cloud-clock-agent.sh"
ORDER = "clock-agent-order"
BASE_FIELDS = ("deployment", "instance", "expires", "source", "worker")
ERRORS = (OSError, ValueError, KeyError, IndexError, TypeError, OverflowError,
          RecursionError, RuntimeError, AttributeError, zlib.error)


def require(ok, message="invalid clock agent evidence"):
    if not ok:
        raise ValueError(message)


def _bytes(path):
    require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1,
            "untrusted path")
    return path.read_bytes()


def _read(path):
    return parse(_bytes(path))


def _approved():
    code, source = _bytes(Path(worker.__file__)), _bytes(worker.SOURCE)
    require(digest(code) == WORKER and digest(source) == worker.REVISION == SOURCE,
            "reviewed worker or text changed")
    catalog = worker.catalog(source)
    require(len(catalog) == 7 and len({t["fragment"] for t in catalog}) == 7)
    return code, source, catalog


def _lease():
    require(_read(sync.POINTER) == LEASE, "different lease")
    folder, lease = vm._load(vm.ROOT, LEASE)
    raw = _bytes(folder / "job.json")
    require(digest(raw) == JOB and lease["machine"] == "n2-custom-30-245760",
            "different instance or approval")
    return folder, lease, parse(raw)


def _guard(folder, lease, job):
    require(_lease() == (folder, lease, job))
    old.guard(folder, LEASE, lease, job)
    require(shift.active()["verification_30cpu"]["invoice"] == "cloud-trial/" + LEASE)
    prior = folder / "lookahead"
    plan = _read(prior / "plan.json")
    data = _read(prior / "live.json")
    done = old.validate(plan, data, time.time())
    handoff = _read(prior / "handoff.json")
    require(plan["key"] == LEASE and plan["instance"] == job["instance_id"]
            and plan["expires"] == job["expires"] and done["drained"]
            and not data["active"] and not done["queued"] and done["tasks"] == 24
            and plan["run"] == handoff["run"] == _read(prior / "boot-receipt.json")["run"]
            and handoff["startup"] == digest(_bytes(prior / "startup.sh")) == PRIOR,
            "previous study has no matching terminal receipt")
    return data


def _identity(folder, lease, job, startup):
    fields = ("id,status,machineType,metadata.items,serviceAccounts,lastStartTimestamp,"
              "scheduling.instanceTerminationAction,scheduling.maxRunDuration,"
              "resourceStatus.scheduling.terminationTimestamp")
    info = parse(vm._instance(lease, "describe", f"--format=json({fields})", timeout=25))
    schedule = info["scheduling"]
    items = info["metadata"]["items"]
    attrs = {item["key"]: item["value"] for item in items}
    stamp = info["lastStartTimestamp"]
    require(str(info["id"]) == job["instance_id"] and info["status"] == "RUNNING"
            and info["machineType"].rsplit("/", 1)[-1] == lease["machine"]
            and not info.get("serviceAccounts") and schedule["instanceTerminationAction"] == "DELETE"
            and int(schedule["maxRunDuration"]["seconds"]) == lease["minutes"] * 60 == 64800
            and info["resourceStatus"]["scheduling"]["terminationTimestamp"] == TERMINATION
            and stamp == _read(folder / "lookahead/handoff.json")["last_start"]
            and 0 <= datetime.fromisoformat(stamp).timestamp() - job["started"] <= 180
            and len(items) == len(attrs) and attrs.keys() <= {"block-project-ssh-keys", "startup-script", ORDER}
            and attrs["block-project-ssh-keys"].upper() == "TRUE"
            and digest(attrs["startup-script"].encode()) == startup,
            "unexpected instance, original deletion schedule or startup metadata")
    return stamp, attrs.get(ORDER)


def _serial(lease):
    return vm._instance(lease, "get-serial-port-output", "--port=1", timeout=25)


def _healthy(folder, job, text, now, after=0):
    recent = sync.records(text, job["started"], now)
    health, feed = recent["INSTITUTE_V1"], recent["INSTITUTE_CHECK"]
    require(all(after < row["at"] <= now and now - row["at"] <= 280 for row in (health, feed))
            and feed["ok"] == feed["total"] == 6 and health["stage"] == "patrol"
            and health["active"] == health["unexplained"] == 0
            and sync.check(health, job["started"], now)["passed"] == len(sync.FILES)
            and health["results"] == _read(folder / "rollup.json")["results"],
            "busy, stale or uncollected verification and feed activity")


def _idle(context, startup):
    folder, lease, job = context
    final = _guard(*context)
    stamp, order = _identity(*context, startup)
    require(order is None, "existing clock order")
    text = _serial(lease)
    _healthy(folder, job, text, time.time())
    frames = re.findall(r"SPARSE_GAME_V1 ([a-f0-9]{64} [A-Za-z0-9+/]+=*)", text)
    require(frames and sync.unpack(frames[-1]) == final and "CLOCK_AGENT_V1 " not in text,
            "previous serial packet missing or another installation exists")
    return stamp, digest(lookahead_worker.encode(final))


def _b64(raw):
    return base64.b64encode(raw).decode("ascii")


def _openssl(*args, data=None):
    return subprocess.run(["/usr/bin/openssl", *map(str, args)], input=data, check=True,
                          capture_output=True, timeout=20).stdout


def _sign(dest, raw):
    key = dest / "private.pem"
    require(not key.stat().st_mode & 0o077 and key.stat().st_nlink == 1 and key.resolve() == key)
    return _openssl("dgst", "-sha256", "-sign", key, data=raw)


def _syntax(script):
    require(len(script) <= 240000 and b"\x00" not in script)
    subprocess.run(["/bin/bash", "-n"], input=script, check=True, timeout=5)
    dispatcher = script.split(b"<<'CLOCK_DISPATCHER'\n", 1)[1].split(b"\nCLOCK_DISPATCHER\n", 1)[0]
    ast.parse(dispatcher)


def inspect():
    context = _lease()
    require(not (context[0] / "clock-agent").exists(), "already staged")
    _approved()
    _syntax(_bytes(TEMPLATE))
    require(b"RSA" in _openssl("list", "-public-key-algorithms"))
    _idle(context, PRIOR)
    print("idle, original DELETE lease, 8 verified, 6 feeds, 24 prior tasks closed")


def install():
    context = _lease()
    folder, lease, job = context
    dest = folder / "clock-agent"
    with vm._lock(folder):
        require(not dest.exists() and not dest.is_symlink(), "installation already recorded")
        code, source, _ = _approved()
        last_start, game = _idle(context, PRIOR)
        template = _bytes(TEMPLATE)
        _syntax(template)
        dest.mkdir(mode=0o700)
        (dest / "jobs").mkdir(mode=0o700)
        private = dest / "private.pem"
        with private.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(_openssl("genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072"))
        public = _openssl("pkey", "-in", private, "-pubout")
        record = dict(lease=LEASE, instance=job["instance_id"], expires=job["expires"], at=time.time(),
                      worker=WORKER, source=SOURCE, last_start=last_start, authority=digest(public),
                      template=digest(template), previous=PRIOR, game=game, incremental_nusd=0)
        record["deployment"] = digest(encode(record))
        config = encode({k: record[k] for k in BASE_FIELDS})
        fields = dict(AUTHORITY=_b64(public), CONFIG=_b64(config), SIGNATURE=_b64(_sign(dest, config)),
                      WORKER_BYTES=_b64(code), SOURCE_BYTES=_b64(source), DEPLOYMENT=record["deployment"],
                      GAME=game, SOURCE=SOURCE, WORKER=WORKER)
        script = template
        for name, value in fields.items():
            token = ("__" + name + "__").encode()
            require(token in script)
            script = script.replace(token, value.encode())
        _syntax(script)
        for name, data in (("worker.py", code), ("Main.lean", source), ("startup.sh", script)):
            (dest / name).write_bytes(data)
        record["startup"] = digest(script)
        funding.save(dest / "installation.json", record)
        require(_idle(context, PRIOR) == (last_start, game))
        vm._instance(lease, "add-metadata", "--metadata-from-file=startup-script=" + str(dest/"startup.sh"),
                     timeout=90)
        require(_idle(context, record["startup"]) == (last_start, game))
        _guard(*context)
        # This is the sole reset request. A missing provider acknowledgement is never retried.
        funding.save(dest / "boot.json", dict(requested=time.time(), deployment=record["deployment"]))
        vm._instance(lease, "reset", timeout=110)
        funding.save(dest / "boot-receipt.json", dict(returned=time.time(), deployment=record["deployment"]))
        print("reset returned, awaiting dispatcher, verification and feed receipts")


def _plan(job, install, tasks, previous):
    record = _read(mission.PROOF)
    scope = dict(goal=mission.GOAL, reviewed_at=record["reviews"][-1]["at"],
                 question="时钟归一化中的统一次数排除和配对开销界，在明确假设下能否逐条核验？",
                 connection="核查一元证书路线的条件性推论；机型归约和统一次数假设仍须另证。",
                 stop="仅对已审定源码及各自依赖闭包编译一次。超时、额外公理或回执矛盾均停止，保留独立语义复核。")
    plan = dict(key=job["key"], start=time.time(), previous=previous, tasks=tasks, incremental_nusd=0,
                proof_scope=scope, **{k: install[k] for k in BASE_FIELDS})
    require(mission.related(plan, record))
    plan["run"] = digest(encode(plan))
    return plan


def _check_plan(plan, catalog):
    require(plan["key"] == LEASE and plan["source"] == SOURCE and plan["worker"] == WORKER
            and digest(encode({k:v for k,v in plan.items() if k != "run"})) == plan["run"])
    ids = [integer(t["index"], 0, len(catalog)-1) for t in plan["tasks"]]
    require(ids and ids == sorted(set(ids)) and plan["tasks"] == [catalog[i] for i in ids])
    return ids


def validate(plan, data, now):
    """Check the sealed job, unique tasks and exact axiom reports. Never invoke Lean here."""
    try:
        catalog = _approved()[2]
        ids = _check_plan(plan, catalog)
        require(set(data) == {"instance","expires","source","worker","run","active","ended","drained","at"}
                and all(data[k] == plan[k] for k in ("instance","expires","source","worker","run"))
                and type(data["at"]) in (float,int) and plan["start"] <= data["at"] <= now
                and data["at"] < plan["expires"] and isinstance(data["active"], list)
                and isinstance(data["ended"], list) and data["drained"] is (not data["active"]))
        seen, deps = set(), {}
        for finished, rows in ((False, data["active"]), (True, data["ended"])):
            for row in rows:
                i = integer(row["index"], 0, len(catalog)-1)
                start = row["start"]
                require(i in ids and i not in seen and type(start) in (int,float)
                        and plan["start"] <= start <= data["at"] and start <= plan["start"]+190)
                seen.add(i)
                if not finished:
                    require(set(row) == {"index","start"} and data["at"] - start <= 90)
                    continue
                require(type(row["end"]) in (int,float) and start < row["end"] <= data["at"]
                        and row["end"] - start <= 90)
                output = {k:v for k,v in row.items() if k not in ("start", "end")}
                require(worker.validate(catalog[i], output))
                for name, axioms in output["axioms"].items():
                    require(deps.setdefault(name, set(axioms)) == set(axioms), "inconsistent dependencies")
        require(seen == set(ids))
    except ERRORS:
        raise ValueError("invalid clock agent receipt") from None


def _installation(folder, job, now):
    require(folder == vm.ROOT / LEASE and digest(_bytes(folder/"job.json")) == JOB)
    install = status._deployment(folder, LEASE, job, now)
    require(install["source"] == SOURCE and install["worker"] == WORKER and install["previous"] == PRIOR)
    return install


def _progress(old_data, data):
    """A running task can only finish. A terminal observation cannot be replaced."""
    if old_data == data:
        return
    require(not old_data["drained"] and old_data["at"] < data["at"], "receipt rollback")
    starts = {r["index"]:r["start"] for r in data["active"] + data["ended"]}
    require(all(starts[r["index"]] == r["start"] for r in old_data["active"])
            and all(r in data["ended"] for r in old_data["ended"]), "receipt conflict")


def receive(folder, text, now):
    """Validate the authenticated instance's serial stream under the existing VM lock."""
    dest = folder / "clock-agent"
    if not (dest/"installation.json").is_file() or not (dest/"boot.json").is_file():
        return None
    job = _read(folder/"job.json")
    install = _installation(folder, job, now)
    boot = _read(dest/"boot.json")
    require(boot["deployment"] == install["deployment"] and job["state"] == "running"
            and _read(sync.POINTER) == LEASE and now < job["expires"])
    plan = _read(dest/"plan.json") if (dest/"plan.json").exists() else None
    if plan:
        status._plan(plan, install, now)
    hb = dest/"heartbeat.json"
    saved = _read(hb) if hb.exists() else None
    path = dest/"receipt.json"
    prior = _read(path) if path.exists() else None
    if prior:
        validate(plan, prior, now)
    frames = re.findall(r"CLOCK_AGENT_V1 ([0-9a-f]{64} [A-Za-z0-9+/]{1,16384}={0,2})(?=\s|$)", text)
    for line in reversed(frames):
        try:
            packet = sync.unpack(line)
            beat, data = packet["heartbeat"], packet["receipt"]
            require(set(packet) == {"heartbeat","receipt"}
                    and set(beat) == {"deployment","instance","expires","at","state","run"}
                    and all(beat[k] == install[k] for k in ("deployment","instance","expires"))
                    and type(beat["at"]) in (int,float)
                    and boot["requested"] < beat["at"] <= now and beat["at"] < job["expires"]
                    and beat["state"] in ("idle","running","done","blocked"))
            if saved and beat["at"] <= saved["at"]:
                continue
            if beat["run"] is None:
                require(not plan and data is None and beat["state"] in ("idle", "blocked"))
            else:
                require(plan and beat["run"] == plan["run"] and plan["start"] <= beat["at"])
                if data is None:
                    require(beat["state"] == "blocked" and not prior)
                else:
                    validate(plan, data, now)
                    require(data["at"] <= beat["at"] and beat["state"] in
                            ("blocked", "done" if data["drained"] else "running"))
                    if prior:
                        _progress(prior, data)
        except ERRORS:
            continue
        if data and data != prior:
            funding.save(dest/"jobs"/plan["run"]/"receipt.json", data)
            funding.save(path, data)
        funding.save(hb, beat)
        return beat
    return saved


def _require_passed(receipt):
    # A terminal timeout or failure consumes the index and stops the entire
    # installation, including later subsets that have never been issued.
    require(receipt["drained"] and receipt["ended"]
            and all(row["state"] == "verified" for row in receipt["ended"]),
            "previous assignment incomplete or failed; no further dispatch")


def dispatch(indices):
    context = _lease()
    folder, lease, job = context
    dest = folder / "clock-agent"
    with vm._lock(folder):
        _guard(*context)
        install = _installation(folder, job, time.time())
        catalog = _approved()[2]
        ids = sorted(indices) if indices else list(range(len(catalog)))
        require(len(ids) == len(set(ids)) and all(type(i) is int and 0 <= i < len(catalog) for i in ids),
                "expected distinct approved task indices")
        _, current = _identity(*context, install["startup"])
        text = _serial(lease)
        now = time.time()
        _healthy(folder, job, text, now, _read(dest/"boot.json")["requested"])
        beat = receive(folder, text, now)
        require(beat and 0 <= now - beat["at"] <= 35 and beat["state"] in ("idle","done"),
                "no fresh idle dispatcher")
        previous = beat["run"]
        if previous is None:
            require(current is None and not (dest/"plan.json").exists(), "unacknowledged dispatch")
        else:
            old_plan = _read(dest/"plan.json")
            data = _read(dest/"receipt.json")
            validate(old_plan, data, now)
            _require_passed(data)
            require(data["run"] == previous
                    and current == _bytes(dest/"jobs"/previous/"order.json").decode(),
                    "pending activity or unexpected metadata")
        for entry in (dest/"jobs").iterdir():
            require(entry.is_dir() and entry.resolve() == entry)
            prior = _read(entry/"plan.json")
            status._plan(prior, install, now)
            require(entry.name == prior["run"] and set(ids).isdisjoint(_check_plan(prior, catalog)),
                    "previously assigned fragment")
            receipt = _read(entry/"receipt.json")
            validate(prior, receipt, now)
            _require_passed(receipt)
        plan = _plan(job, install, [catalog[i] for i in ids], previous)
        order = {k:plan[k] for k in (*BASE_FIELDS, "start","run","previous")}
        body = encode(dict(order, indices=ids))
        require(digest(_openssl("pkey", "-in", dest/"private.pem", "-pubout")) == install["authority"])
        packet = dict(body=_b64(body), signature=_b64(_sign(dest, body)))
        target = dest/"jobs"/plan["run"]
        target.mkdir(mode=0o700)
        funding.save(target/"plan.json", plan)
        funding.save(target/"order.json", packet)
        if previous is not None:
            require(_read(dest/"jobs"/previous/"receipt.json") == data)
            (dest/"receipt.json").unlink()
        funding.save(dest/"plan.json", plan)
        _guard(*context)
        require(mission.related(plan, _read(mission.PROOF)) and time.time() - beat["at"] <= 35,
                "review or dispatcher status changed")
        # Record before issuing the one write. No transport error can lead to a replay.
        funding.save(target/"sent.json", dict(at=time.time(), run=plan["run"], order=digest(encode(packet))))
        vm._instance(lease, "add-metadata", "--metadata-from-file=" + ORDER + "=" + str(target/"order.json"),
                     timeout=60)
        require(_identity(*context, install["startup"])[1] == encode(packet).decode(),
                "no matching dispatch acknowledgement")
        print("signed dispatch", plan["run"], len(ids), "awaiting actual worker receipts")


def collect(seconds=300):
    context = _lease()
    folder, lease, job = context
    dest = folder / "clock-agent"
    install = _installation(folder, job, time.time())
    _identity(*context, install["startup"])
    boot = _read(dest/"boot.json")
    deadline = min(job["expires"], time.time() + seconds)
    while time.time() < deadline:
        text = _serial(lease)
        require(not re.search(r"CLOCK_AGENT_INSTALL_(?:ERROR_\d+|BUSY)", text),
                "installation refused, check the original machine")
        with vm._lock(folder):
            now = time.time()
            beat = receive(folder, text, now)
            plan = _read(dest/"plan.json") if (dest/"plan.json").exists() else None
            if beat and beat["run"] == (plan["run"] if plan else None) and 0 <= now-beat["at"] <= 35:
                require(beat["state"] != "blocked", "dispatcher blocked; no automatic retry")
                try:
                    _healthy(folder, job, text, now, boot["requested"])
                except (ValueError, KeyError):
                    pass  # Wait for fresh post-boot receipts from both preserved services.
                else:
                    if not plan and beat["state"] == "idle":
                        print("dispatcher idle, original verification and six feeds confirmed")
                        return
                    if plan and beat["state"] == "done":
                        data = _read(dest/"receipt.json")
                        validate(plan, data, now)
                        require(data["drained"] and _read(dest/"jobs"/plan["run"]/"receipt.json") == data)
                        passed = sum(r["state"] == "verified" for r in data["ended"])
                        print("terminal receipts", len(data["ended"]), "verified", passed)
                        require(passed == len(plan["tasks"]), "some proof checks did not pass")
                        return
        time.sleep(4)
    raise TimeoutError("awaiting receipts; collect again without replaying any task")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("inspect")
    sub.add_parser("install").add_argument("--reset-idle", action="store_true", required=True)
    sub.add_parser("dispatch").add_argument("indices", nargs="*", type=int)
    sub.add_parser("collect").add_argument("--seconds", type=int, default=300, choices=range(1,901),
                                            metavar="1..900")
    args = parser.parse_args()
    if args.action == "inspect":
        inspect()
    elif args.action == "install":
        install()
    elif args.action == "dispatch":
        dispatch(args.indices)
    else:
        collect(args.seconds)


if __name__ == "__main__":
    main()
