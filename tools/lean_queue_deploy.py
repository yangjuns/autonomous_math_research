"""Signed data-only Lean queue. After retirement use the on-demand verifier.

python3 -B -m tools.lean_queue_deploy inspect
python3 -B -m tools.lean_queue_deploy dispatch [source_sha256 ...]
python3 -B -m tools.lean_queue_deploy collect

Only a fresh, matching VM acknowledgement allows the next metadata write.
Receive or collect never dispatches. A job is not a proof credit.
"""
import argparse
from pathlib import Path
import re
import time
import zlib

import cloud_trial as vm
import funding
from lab import mission
from lab.providers import parse
from lab.store import digest, encode
from tools import clock_agent_deploy as old, verification_sync as sync
from tools import lean_queue_sources as sources, lean_queue_worker as worker
from tools.clock_agent_deploy import _bytes, _read, require


TEMPLATE = vm.BASE / "deploy/cloud-lean-queue.sh"
RESIDENT_WORKER = "dfcbb4fc27e9ffe38499753a3333ea1cdb38eae4a18770d400f68626cb833a71"
WORKER = "3579de2eac11ef067d1ff975b1508c4b4ae8828f2ad091a0142f8d3a2f82f838"
ATTRIBUTE = "lean-queue-order"
SEATS = 30
FRESH = 35
FIELDS = ("deployment", "instance", "expires", "worker", "seats", "excluded")
FRAME = re.compile(r"LEAN_QUEUE_V1 ([0-9a-f]{64} [A-Za-z0-9+/]{1,160000}={0,2})(?=\s|$)")


def _old(folder, job, now):
    # Preserve the original order, its full exact proof and all six dependency closures.
    path = folder/"clock-agent"
    install = old._installation(folder, job, now)
    plan, receipt = _read(path/"plan.json"), _read(path/"receipt.json")
    old.status._plan(plan, install, now)
    old.validate(plan, receipt, now)
    old._require_passed(receipt)
    archive = path/"jobs"/plan["run"]
    require(len(plan["tasks"]) == 7 and _read(archive/"receipt.json") == receipt
            and _read(archive/"plan.json") == plan, "unsealed original checks")
    return install, receipt, _bytes(archive/"order.json").decode()


def _identity(context, startup):
    folder, lease, job = context
    original, _, order = _old(folder, job, time.time())
    fields = ("id,status,machineType,metadata.items,serviceAccounts,lastStartTimestamp,"
              "scheduling.instanceTerminationAction,scheduling.maxRunDuration,"
              "resourceStatus.scheduling.terminationTimestamp")
    info = parse(vm._instance(lease, "describe", f"--format=json({fields})", timeout=25))
    attrs = {r["key"]:r["value"] for r in info["metadata"]["items"]}
    require(str(info["id"]) == job["instance_id"] and info["status"] == "RUNNING"
            and info["machineType"].rsplit("/",1)[-1] == lease["machine"] and not info.get("serviceAccounts")
            and info["scheduling"]["instanceTerminationAction"] == "DELETE"
            and int(info["scheduling"]["maxRunDuration"]["seconds"]) == 64800
            and info["resourceStatus"]["scheduling"]["terminationTimestamp"] == old.TERMINATION
            and info["lastStartTimestamp"] == original["last_start"]
            and len(attrs) == len(info["metadata"]["items"])
            and attrs.keys() <= {"block-project-ssh-keys","startup-script",old.ORDER,ATTRIBUTE}
            and attrs["block-project-ssh-keys"].upper() == "TRUE" and attrs[old.ORDER] == order
            and digest(attrs["startup-script"].encode()) == startup, "unexpected instance, deadline or metadata")
    return attrs.get(ATTRIBUTE)


def _health(context, text, now, after):
    folder, _, job = context
    old._healthy(folder, job, text, now, after)
    install, receipt, _ = _old(folder, job, now)
    for raw in reversed(re.findall(r"CLOCK_AGENT_V1 ([0-9a-f]{64} [A-Za-z0-9+/]{1,16384}={0,2})(?=\s|$)",text)):
        try:
            sample = sync.unpack(raw)
            beat = sample["heartbeat"]
        except old.ERRORS:
            continue
        require(beat["state"] == "done" and beat["run"] == receipt["run"]
                and all(beat[k] == install[k] for k in ("instance","deployment","expires"))
                and after < beat["at"] <= now and now - beat["at"] <= FRESH
                and sample["receipt"] == receipt, "original work pending or stale")
        return
    raise ValueError("missing original terminal receipt")


def _idle(context, startup):
    old._guard(*context)
    require(_identity(context, startup) is None, "existing Lean order")
    text = old._serial(context[1])
    _health(context, text, time.time(), 0)
    require("LEAN_QUEUE_V1 " not in text, "queue already installed")


def _approved(tasks):
    require(digest(_bytes(Path(worker.__file__))) == WORKER, "worker revision changed")
    items = []
    for task in tasks:
        source = sources.source(task)
        require(sources.task_id(task) == worker.task_id(task) and digest(source) == task["fragment"]
                and worker.validate_source(task,source), "unapproved closure")
        items.append(dict(task=task,text=source.decode()))
    return items


def inspect():
    from tools import lean_handoff
    if lean_handoff.switched():
        from tools import lean_demand
        print(lean_demand.run())
        return
    context = old._lease()
    folder, _, job = context
    require(not (folder/"lean-queue").exists(), "installation already staged")
    old._syntax(_bytes(TEMPLATE))
    original, _, _ = _old(folder,job,time.time())
    items = _approved(sources.catalog())
    _idle(context, original["startup"])
    print("idle, original 7 receipts, 8 verified, 6 feeds, approved tasks", len(items))


def install():
    context = old._lease()
    folder, lease, job = context
    dest = folder/"lean-queue"
    with vm._lock(folder):
        from tools import lean_handoff
        require(not lean_handoff.switched(), "resident retired")
        require(not dest.exists() and not dest.is_symlink(), "installation already recorded")
        original, receipt, _ = _old(folder,job,time.time())
        _idle(context, original["startup"])
        code = _bytes(Path(worker.__file__))
        template = _bytes(TEMPLATE)
        _approved(sources.catalog())
        record = dict(lease=old.LEASE, instance=job["instance_id"], expires=job["expires"], at=time.time(),
                      previous=original["deployment"], terminal=digest(encode(receipt)), worker=digest(code),
                      authority=original["authority"], seats=SEATS, template=digest(template), incremental_nusd=0,
                      excluded=sorted(r["fragment"] for r in receipt["ended"]))
        record["deployment"] = digest(encode(record))
        cfg = encode({k:record[k] for k in FIELDS})
        script = template
        for name, value in dict(CONFIG=old._b64(cfg), CODE=old._b64(code), WORKER=record["worker"],
                                AUTHORITY=record["authority"], TERMINAL=record["terminal"],
                                DEPLOYMENT=record["deployment"],
                                SIGNATURE=old._b64(old._sign(folder/"clock-agent",cfg))).items():
            placeholder = ("__" + name + "__").encode()
            require(placeholder in script)
            script = script.replace(placeholder,value.encode())
        old._syntax(script)
        require(digest(old._openssl("pkey","-in",folder/"clock-agent/private.pem","-pubout"))
                == original["authority"], "signing identity changed")
        dest.mkdir(mode=0o700)
        (dest/"jobs").mkdir(mode=0o700)
        (dest/"startup.sh").write_bytes(script)
        (dest/"worker.py").write_bytes(code)
        record["startup"] = digest(script)
        funding.save(dest/"installation.json",record)
        _idle(context,original["startup"])
        vm._instance(lease,"add-metadata","--metadata-from-file=startup-script="+str(dest/"startup.sh"),timeout=90)
        _idle(context,record["startup"])
        old._guard(*context)
        funding.save(dest/"boot.json",dict(deployment=record["deployment"],requested=time.time()))
        vm._instance(lease,"reset",timeout=110)
        funding.save(dest/"boot-receipt.json",dict(deployment=record["deployment"],returned=time.time()))
        print("one reset returned, await fresh queue and original service receipts")


def _installation(folder, now):
    dest = folder/"lean-queue"
    job = _read(folder/"job.json")
    record = _read(dest/"installation.json")
    boot = _read(dest/"boot.json")
    original = _read(folder/"clock-agent/installation.json")
    require(folder.name == record["lease"] == old.LEASE and digest(encode(job)) == old.JOB
            and record["instance"] == job["instance_id"] and record["expires"] == job["expires"]
            and record["seats"] == SEATS and original["deployment"] == record["previous"]
            and original["authority"] == record["authority"]
            and record["terminal"] == digest(encode(_read(folder/"clock-agent/receipt.json")))
            and record["at"] <= boot["requested"] <= now and record["incremental_nusd"] == 0
            and boot["deployment"] == record["deployment"] == digest(encode(
                {k:v for k,v in record.items() if k not in ("startup","deployment")}))
            and digest(_bytes(dest/"startup.sh")) == record["startup"]
            and digest(_bytes(dest/"worker.py")) == record["worker"] in (RESIDENT_WORKER, WORKER)
            and digest(_bytes(Path(worker.__file__))) == WORKER)
    return record


def _signatures(task):
    return {worker.task_id(task), (task["source"],task["target"]), (task["fragment"],task["target"])}


def _plan(path, record):
    plan = _read(path/"plan.json")
    require(path.name == plan["run"] == digest(encode({k:v for k,v in plan.items() if k!="run"}))
            and all(plan[k] == record[k] for k in FIELDS) and record["at"] <= plan["start"] < record["expires"]
            and plan["incremental_nusd"] == 0 and 1 <= len(plan["tasks"]) <= 128)
    return plan


def _validate(path, record, data, now):
    plan = _plan(path,record)
    tasks = {worker.task_id(t):t for t in plan["tasks"]}
    require(set(data) == {"run","order","deployment","accepted","at","active","ended"}
            and data["deployment"] == record["deployment"] and data["run"] == plan["run"]
            and data["order"] == digest(_bytes(path/"order.json"))
            and plan["start"] <= data["accepted"] <= data["at"] <= now and data["at"] < record["expires"]
            and len(data["active"]) <= SEATS and len(tasks) == len(plan["tasks"]))
    seen = set()
    for finished, rows in ((False,data["active"]),(True,data["ended"])):
        require(isinstance(rows,list))
        for row in rows:
            ident = row["id"]
            require(ident in tasks and ident not in seen and data["accepted"] <= row["start"] <= data["at"])
            seen.add(ident)
            if finished:
                require(set(row) == {"id","start","end","result"} and row["start"] < row["end"] <= data["at"]
                        and row["end"] - row["start"] <= 90
                        and (row["result"] is None or worker.validate(tasks[ident],row["result"])))
            else:
                require(set(row) == {"id","start"})
    return plan


def _advance(prior, data):
    require(prior["accepted"] == data["accepted"] and prior["at"] < data["at"])
    starts = {r["id"]:r["start"] for r in data["active"]+data["ended"]}
    require(all(starts.get(r["id"]) == r["start"] for r in prior["active"])
            and all(r in data["ended"] for r in prior["ended"]), "receipt rollback")


def receive(folder, text, now):
    """Mirror only validated ACKs and cumulative receipts under the VM sync lock."""
    dest = folder/"lean-queue"
    if not (dest/"boot.json").is_file():
        return
    record = _installation(folder,now)
    boot = _read(dest/"boot.json")["requested"]
    require(_read(sync.POINTER) == old.LEASE and now < record["expires"])
    hb = dest/"heartbeat.json"
    beat = _read(hb) if hb.exists() else None
    seen = set()
    for raw in reversed(FRAME.findall(text)):
        try:
            data = sync.unpack(raw)
            require(data["deployment"] == record["deployment"] and boot < data["at"] <= now
                    and data["at"] < record["expires"])
            if "head" in data:
                require(set(data) == {"at","deployment","head","blocked"} and type(data["blocked"]) is bool
                        and (data["head"] is None or re.fullmatch("[a-f0-9]{64}",data["head"])))
                if not beat or data["at"] > beat["at"]:
                    beat = data
                    funding.save(hb,beat)
                continue
            run = data["run"]
            if run in seen:
                continue
            require(re.fullmatch("[a-f0-9]{64}",run))
            path = dest/"jobs"/run
            receipt = path/"receipt.json"
            _validate(path,record,data,now)
            if receipt.exists():
                prior = _read(receipt)
                _validate(path,record,prior,now)
                if prior["at"] >= data["at"]:
                    seen.add(run)
                    continue
                _advance(prior,data)
            funding.save(receipt,data)
            seen.add(run)
        except old.ERRORS:
            continue
    return beat


def _reports(dest, record, now):
    reports = {}
    for path in (dest/"jobs").iterdir():
        require(path.is_dir() and path.resolve() == path)
        if not (path/"receipt.json").exists():
            continue
        data = _read(path/"receipt.json")
        plan = _validate(path,record,data,now)
        reports[plan["run"]] = (plan,data)
    return reports


def read(root, now):
    """Keep sealed outcomes independent of heartbeat and live task freshness."""
    unknown = dict(state="unavailable",fresh=False,seats=SEATS,active=None,queued=None,completed=None,failed=None,
                   total=None,sources=None,at=None,expires=None)
    try:
        root = Path(root).absolute()
        require(_read(root/"verification30.json") == old.LEASE)
        folder = root/old.LEASE
        dest = folder/"lean-queue"
        record = _installation(folder,now)
        hb = _read(dest/"heartbeat.json")
        require(hb["deployment"] == record["deployment"] and _read(dest/"boot.json")["requested"] < hb["at"] <= now
                and hb["at"] < record["expires"] and type(hb["blocked"]) is bool)
        reports = _reports(dest,record,now)
        pending = [p for p in (dest/"jobs").iterdir() if p.name not in reports]
        head = hb["head"]
        if pending:
            require(len(pending) == 1)
            sent = _plan(pending[0],record)
            require(head in (sent["run"],sent["previous"]))
            head = sent["previous"]
        total = active = completed = failed = 0
        originals, seen = set(), set()
        fresh = now < record["expires"] and now-hb["at"] <= FRESH
        current = True
        while head:
            require(head in reports and head not in seen)
            seen.add(head)
            plan, data = reports[head]
            head = plan["previous"]
            total += len(plan["tasks"])
            originals.update(t["source"] for t in plan["tasks"])
            active += len(data["active"])
            if len(data["ended"]) != len(plan["tasks"]):
                current &= now-data["at"] <= FRESH and all(now-r["start"] <= 90 for r in data["active"])
            for row in data["ended"]:
                if row["result"] and row["result"]["state"] == "verified":
                    completed += 1
                else:
                    failed += 1
        # Dispatch can add a new order between reading the chain and returning.
        require(seen == reports.keys() and active <= SEATS and _read(dest/"heartbeat.json") == hb
                and {p.name for p in (dest/"jobs").iterdir()} == seen | {p.name for p in pending})
        queued = total-active-completed-failed
        live = fresh and current and not hb["blocked"] and not pending
        if pending:
            state = "awaiting"
        elif hb["blocked"]:
            state = "blocked" if fresh else "stale"
        elif total and completed+failed == total:
            state = "failed" if failed else "done"
        elif not live:
            state = "stale"
        else:
            state = "active" if active or queued else "idle"
        return dict(state=state,fresh=fresh,seats=SEATS,active=active if live else None,queued=queued if live else None,
                    completed=completed,failed=failed,total=total,sources=len(originals),at=hb["at"],
                    expires=record["expires"])
    except old.ERRORS:
        return unknown


def _new_order(dest, record, selected, now, beat, current, status):
    # The selector runs before the VM lock. Rebuild its approved set from the
    # refreshed receipts even for direct dispatches from the command line.
    from tools import lean_queue_refill as refill

    require(beat and not beat["blocked"] and beat["at"] == status["at"]
            and 0 <= now-beat["at"] <= FRESH, "no live consumer")
    head = beat["head"]
    require(head and current == _bytes(dest/"jobs"/head/"order.json").decode(),
            "no matching acknowledgement for current metadata")
    groups = refill._catalog(record["excluded"])
    remaining = refill._remaining(dest,record,groups,status,now)
    tasks = [task for revision, pending in remaining.items()
             if not selected or revision in selected for task in pending]
    originals = sorted({t["source"] for t in tasks})
    require(tasks and (not selected or set(selected) == set(originals)),
            "no unused authorized targets or unknown source")
    require(len(tasks) <= SEATS - status["active"] - status["queued"], "insufficient free seats")
    proof = _read(mission.PROOF)
    reviews = {revision:sources.metadata(revision) for revision in originals}
    for item in reviews.values():
        item["proof_scope"]["reviewed_at"] = proof["reviews"][-1]["at"]
        require(mission.related(item,proof))
    plan = dict(start=time.time(),previous=head,incremental_nusd=0,tasks=tasks,reviews=reviews,
                **{k:record[k] for k in FIELDS})
    plan["run"] = digest(encode(plan))
    # No paths, commentary, ledger entries or signing material enter the order.
    order = {k:plan[k] for k in (*FIELDS,"run","start","previous")}
    payload = encode(dict(order,items=_approved(tasks)))
    require(len(payload) <= 1048576,"oversize queue order")
    body = zlib.compress(payload,9)
    packet = dict(body=old._b64(body),signature=old._b64(old._sign(dest.parent/"clock-agent",body)))
    require(len(encode(packet)) <= 230000,"oversize signed metadata")
    return plan, packet


def dispatch(selected):
    from tools import lean_handoff
    if lean_handoff.switched():
        from tools import lean_demand
        result = lean_demand.run(execute=True, selected=selected)
        print(result)
        require(result["state"] != "blocked", "on-demand verification blocked")
        return
    context = old._lease()
    folder,lease,job = context
    dest = folder/"lean-queue"
    with vm._lock(folder):
        require(not lean_handoff.switched(), "resident retired")
        old._guard(*context)
        record = _installation(folder,time.time())
        current = _identity(context,record["startup"])
        text = old._serial(lease)
        now = time.time()
        _health(context,text,now,_read(dest/"boot.json")["requested"])
        beat = receive(folder,text,now)
        status = read(vm.ROOT,now)
        require(status["state"] in ("active","idle","done") and status["fresh"] is True
                and status["failed"] == 0, "queue stale, failed or not ready")
        plan, packet = _new_order(dest,record,selected,now,beat,current,status)
        path = dest/"jobs"/plan["run"]
        old._guard(*context)
        proof = _read(mission.PROOF)
        require(all(mission.related(item,proof) for item in plan["reviews"].values())
                and read(vm.ROOT,time.time()) == status, "changed proof review or queue status")
        path.mkdir(mode=0o700)
        funding.save(path/"plan.json",plan)
        funding.save(path/"order.json",packet)
        funding.save(path/"sent.json",dict(at=time.time(),run=plan["run"],order=digest(encode(packet))))
        # A sent directory without an ACK blocks replacement, even if the CLI timed out.
        vm._instance(lease,"add-metadata","--metadata-from-file="+ATTRIBUTE+"="+str(path/"order.json"),timeout=60)
        require(_identity(context,record["startup"]) == encode(packet).decode(), "unknown metadata result")
        print("signed",plan["run"],"sources",len(plan["reviews"]),"tasks",len(plan["tasks"]))


def collect(seconds=300):
    from tools import lean_handoff
    if lean_handoff.switched():
        from tools import lean_demand
        result = lean_demand.run(execute=True, collect_only=True)
        print(result)
        require(result["state"] != "blocked", "on-demand verification unresolved")
        return
    context = old._lease()
    folder,lease,job = context
    dest = folder/"lean-queue"
    record = _installation(folder,time.time())
    _identity(context,record["startup"])
    deadline = min(job["expires"],time.time()+seconds)
    while time.time() < deadline:
        text = old._serial(lease)
        require("LEAN_QUEUE_INSTALL_ERROR_" not in text,"installation refused")
        with vm._lock(folder):
            require(not lean_handoff.switched(), "resident retired")
            now = time.time()
            beat = receive(folder,text,now)
            status = read(vm.ROOT,now)
            require(not beat or not beat["blocked"], "consumer blocked, no retry")
            pending = any(not (p/"receipt.json").is_file() for p in (dest/"jobs").iterdir())
            if not pending and status["state"] in ("idle","done","failed"):
                try:
                    _health(context,text,now,_read(dest/"boot.json")["requested"])
                except (ValueError,KeyError):
                    pass
                else:
                    print(status,flush=True)
                    require(status["state"] != "failed","one or more terminal checks failed")
                    return
        time.sleep(4)
    raise TimeoutError("collect again without resubmission")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action",required=True)
    sub.add_parser("inspect")
    sub.add_parser("install").add_argument("--reset-idle",action="store_true",required=True)
    sub.add_parser("dispatch").add_argument("sources",nargs="*")
    sub.add_parser("collect").add_argument("--seconds",type=int,default=300,choices=range(1,901),metavar="1..900")
    args = parser.parse_args()
    if args.action == "inspect":
        inspect()
    elif args.action == "install":
        install()
    elif args.action == "dispatch":
        dispatch(args.sources)
    else:
        collect(args.seconds)


if __name__ == "__main__":
    main()
