"""One bounded study on the existing lease. No VM creation, renewal, or API call."""
import json
from pathlib import Path
import re
import subprocess
import sys
import time

import cloud_trial as vm
import funding
from lab import mission, shift
from lab.store import digest, encode
from tools import lookahead_worker as worker, verification_sync as sync, lookahead_status

BASE = Path(__file__).resolve().parents[1]


def require(value, error):
    if not value:
        raise ValueError(error)


def build(key, job, now):
    source = Path(worker.__file__).read_bytes()
    bootstrap = (BASE / "deploy/cloud-lookahead.sh").read_text()
    compile(source, "worker.py", "exec")
    record = funding.read(mission.PROOF)
    scope = dict(goal=mission.GOAL, reviewed_at=record["reviews"][-1]["at"],
                 question="预读 d 列后能否兼顾间隔 g 和命中每个出现 k 次的行？",
                 connection="检验单边拒绝认证的稀疏交集论证，区分有限信息限制和一般分离。",
                 stop="每个有限题独立两种递推，不同结果、节点上限或超时均判未决。不得外推到无限或一般复杂性下界。")
    plan = dict(key=key, instance=job["instance_id"], expires=job["expires"], start=now,
                source=digest(source), bootstrap=digest(bootstrap.encode()),
                seats=worker.SEATS, tasks=worker.catalog(), incremental_nusd=0,
                proof_scope=scope, limit=worker.LIMIT, seconds=worker.SECONDS)
    plan["run"] = digest(encode(plan))
    public = {k: plan[k] for k in ("run", "source", "tasks", "seats", "expires")}
    require(source.endswith(b"\n") and b"\nPY_END\n" not in source, "worker source framing")
    script = (bootstrap.replace("__WORKER__\n", source.decode()).replace("__CONFIG__", worker.encode(public).decode())
              .replace("__RUN__",plan["run"]).replace("__SOURCE__",plan["source"]))
    embedded = script.split("<<'PY_END'\n", 1)[1].split("PY_END\n", 1)[0]
    require(embedded.encode() == source, "worker transfer mismatch")
    require(len({q["id"] for q in plan["tasks"]}) == len(plan["tasks"]) and len(script.encode()) < 240000,
            "invalid work set")
    subprocess.run(["/bin/bash", "-n"], input=script, text=True, check=True)
    return plan, script


def guard(folder, key, lease, job):
    require(funding.read(sync.POINTER) == key and vm.read(folder/"job.json") == job
            and job["key"] == key and job["decision"] == "approved" and job["state"] == "running"
            and job["cleanup"] == "automatic" and lease["verification"] is True
            and job["expires"] == job["started"] + lease["minutes"]*60 and job["expires"] > time.time()+1800
            and lease["minutes"] == 1080 and job["authorized_usd"] == lease["budget_usd"] == 40
            and shift.active() and not any((shift.LAB/path).exists() for path in
                ("STOP","stop","night-watch/STOP","night-watch/stop")), "lease unavailable")
    shift.check(folder, lease["budget_usd"]*10**9)
    old = vm.read(folder/"proof-pool.json")
    final = vm.read(folder/"maintenance-final.json")
    require(old["instance"]==job["instance_id"] and old["maintenance"] is True
            and old["run"]==final["run"] and final["stopped"] is True and old["stopped"]==final["at"],
            "maintenance retirement unverified")


def identity(lease, job):
    text = vm._instance(lease, "describe",
         "--format=json(id,status,metadata.items,serviceAccounts,scheduling.instanceTerminationAction,"
         "scheduling.maxRunDuration,lastStartTimestamp)", timeout=30)
    data = json.loads(text)
    schedule = data["scheduling"]
    require(str(data["id"]) == job["instance_id"] and data["status"]=="RUNNING" and not data.get("serviceAccounts")
            and schedule["instanceTerminationAction"]=="DELETE" and int(schedule["maxRunDuration"]["seconds"]) == 64800,
            "VM or deadline mismatch")
    return data["lastStartTimestamp"], next(a["value"] for a in data["metadata"]["items"] if a["key"]=="startup-script")


def install():
    key = funding.read(sync.POINTER)
    folder, lease = vm._load(vm.ROOT, key)
    job = vm.read(folder/"job.json")
    dest = folder/"lookahead"
    with vm._lock(folder):
        require(not dest.exists(), "deployment already registered")
        guard(folder,key,lease,job)
        before, script = identity(lease, job)
        require(script == (folder/"stop-maintenance.sh").read_text(), "unexpected current startup")
        raw = vm._instance(lease,"get-serial-port-output","--port=1",timeout=25)
        now = time.time()
        recent = sync.records(raw,job["started"],now)
        health, feed = recent["INSTITUTE_V1"], recent["INSTITUTE_CHECK"]
        require(health["stage"]=="patrol" and health["active"]==0 and health["unexplained"]==0
                and vm.read(folder/"rollup.json")["results"]==health["results"]
                and all(0 <= now-row["at"] <= 280 for row in (health,feed)), "uncollected work or stale patrol")
        plan, script = build(key, job, now)
        require(mission.related(plan, funding.read(mission.PROOF)), "unrelated research scope")
        dest.mkdir(mode=0o700)
        (dest/"startup.sh").write_text(script)
        funding.save(dest/"plan.json",plan)
        funding.save(dest/"handoff.json",dict(at=now, run=plan["run"], previous=digest((folder/"stop-maintenance.sh").read_bytes()),
                     startup=digest(script.encode()), last_start=before, purpose="research", incremental_nusd=0))
        guard(folder,key,lease,job)
        vm._instance(lease,"add-metadata","--metadata-from-file=startup-script="+str(dest/"startup.sh"),timeout=90)
        require(identity(lease, job) == (before, script), "no matching installation")
        guard(folder,key,lease,job)
        require(mission.related(plan,funding.read(mission.PROOF)), "changed research scope")
        # A reset keeps the existing VM allocation and scheduled deletion time.
        # No stop/start, changes to the signed VM plan or new compute purchases.
        funding.save(dest/"boot.json",dict(requested=time.time(), run=plan["run"]))
        vm._instance(lease,"reset",timeout=110)
        funding.save(dest/"boot-receipt.json",dict(returned=time.time(), run=plan["run"]))
        print("boot request returned",len(plan["tasks"]),plan["seats"],flush=True)


def validate(plan, data, now):
    require(digest(encode({k:v for k,v in plan.items() if k!="run"})) == plan["run"], "invalid scope digest")
    result, agents = lookahead_status.read_validated(plan,data,now)
    for row in data["ended"]:
        answer, opponent, error = row["strategy"], row["adversary"], row["reason"]
        require(row["steps"] <= plan["limit"]+1 and type(row["split"]) is int and 0 <= row["split"] <= row["steps"],
                "invalid counter")
        if row["state"]=="failed":
            require(error in ("states","deadline","mismatch"), "missing stop reason")
        else:
            require(error is None and 0 < row["split"] < row["steps"]
                    and type(answer) is bool and type(opponent) is bool and answer != opponent
                    and (row["state"]=="witness") == opponent, "mismatched game result")
    return result


def receive(folder, text, now):
    work = folder / "lookahead"
    if not (work/"plan.json").exists():
        return
    plan = vm.read(work/"plan.json")
    job = vm.read(folder/"job.json")
    require(plan["key"] == folder.name and plan["instance"] == job["instance_id"]
            and job["expires"] == plan["expires"], "wrong study")
    path = work/"live.json"
    saved = vm.read(path) if path.exists() else None
    frames = re.findall(r'SPARSE_GAME_V1 ([0-9a-f]{64} [A-Za-z0-9+/]+=*)',text)
    for line in reversed(frames):
        try:
            data = sync.unpack(line)
            if saved and data["at"] <= saved["at"]:
                return
            result = validate(plan, data, now)
            if saved:
                done = {r["id"]:r for r in data["ended"]}
                require(all(done.get(x["id"])==x for x in saved["ended"]), "inconsistent results")
        except (TypeError, KeyError, ValueError, IndexError, RecursionError, OverflowError, sync.zlib.error):
            continue
        funding.save(path, data)
        return result


def collect(seconds=900):
    """Read a newly launched job without waiting for the two-minute patrol."""
    key = funding.read(sync.POINTER)
    folder, lease = vm._load(vm.ROOT, key)
    job = vm.read(folder/"job.json")
    dest = folder/"lookahead"
    receipt = vm.read(dest/"boot.json")
    stamp, script = identity(lease, job)
    require(script == (dest/"startup.sh").read_text() and
            receipt["run"] == vm.read(dest/"plan.json")["run"], "wrong deployment")
    print("same boot timestamp", stamp == vm.read(dest/"handoff.json")["last_start"], flush=True)
    deadline = min(job["expires"], receipt["requested"]+seconds)
    while time.time() < deadline and funding.read(sync.POINTER) == key:
        raw = vm._instance(lease,"get-serial-port-output","--port=1",timeout=25)
        now = time.time()
        with vm._lock(folder):
            receive(folder, raw, now)
        failure = re.findall(r"SPARSE_GAME_DEPLOY_ERROR_[0-9]+", raw)
        require(not failure, failure[-1] if failure else "startup failed")
        samples = sync.records(raw, job["started"], now)
        fresh = [k for k in ("INSTITUTE_V1","INSTITUTE_CHECK")
                 if samples.get(k,{}).get("at",0) > receipt["requested"]]
        counters = {}
        if (dest/"live.json").is_file():
            result = validate(vm.read(dest/"plan.json"), vm.read(dest/"live.json"), now)
            counters = {k:result[k] for k in ("active","peak","refilled","queued","delivered","failed","drained")}
        print(fresh, counters, flush=True)
        if counters.get("drained") and len(fresh)==2:
            return
        time.sleep(5 if not counters.get("drained") else 15)
    raise TimeoutError("check last recorded receipt")


if __name__ == "__main__" and sys.argv[1:] == ["collect"]:
    collect()
elif __name__ == "__main__" and len(sys.argv) == 1:
    install()
