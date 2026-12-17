"""Provision two isolated, expiring queue shards. No credentials or private content on either host."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
import subprocess
import time
import zlib

import budget_policy
import cloud_trial as vm
from lab import shift
from lab.store import digest, encode
from tools import growth_study as study, verification_sync as sync, queue_node

POINTER = vm.ROOT/"analysis-fleet.json"
MINUTES = 150
NODES = 2


def check(condition):
    if not condition:
        raise ValueError("inconsistent queue lease")


def stage(run, shard, base, now):
    config=dict(run=run,shard=shard,expires=now+60*MINUTES-180)
    source=Path(queue_node.__file__).read_text()
    compile(source,"service.py","exec")
    script=(vm.BASE/"deploy/cloud-queue-node.sh").read_text().replace(
        "__SOURCE__",source).replace("__CONFIG__",json.dumps(config))
    subprocess.run(["bash","-n"],input=script,text=True,check=True)
    plan=dict(agents=True,queue_node=True,run=run,shard=shard,cli=base["cli"],project=base["project"],
              name=f"analysis-queue-{run[:10]}-{shard}",zone="us-central1-a",machine="n2-custom-2-2048",
              minutes=MINUTES,budget_usd=1,estimate_usd=0.20,script=script,
              summary="实分析独立队列分片，2 核。仅同步题号及完成状态，八秒回报。无外网地址，150 分钟自动删除。")
    receipt=budget_policy.receipt(dict(plan,state="pending"),cloud=True)
    key=digest(encode(plan))
    folder=vm.ROOT/key
    folder.mkdir(mode=0o700)
    vm.save(folder/"plan.json",plan)
    shift.claim(folder,10**9)
    vm.save(folder/"job.json", dict(receipt,key=key,time=now,started=now,decision="approved",
                                   state="starting",cleanup="automatic",expires=now+60*MINUTES))
    return key


def launch(key):
    folder,plan=vm._load(vm.ROOT,key)
    shift.check(folder,10**9)
    job=vm.read(folder/"job.json")
    check(job["state"]=="starting" and job["decision"]=="approved" and plan.get("queue_node")
          and not study._stopped() and vm.read(POINTER)["keys"][plan["shard"]]==key)
    ident=vm._create(folder,plan)
    vm.save(folder/"job.json",dict(job,state="running",instance_id=ident))
    print("launched queue shard",plan["shard"],flush=True)


def provision():
    with vm._lock(vm.ROOT):
        now=time.time()
        check(not POINTER.exists() and not study._stopped() and now+60*MINUTES<shift.active()["end"])
        _,base=vm._load(vm.ROOT,vm.read(sync.POINTER))
        check(base["verification"] is True)
        run=secrets.token_hex(16)
        keys=[stage(run,i,base,now) for i in range(NODES)]
        vm.save(POINTER,dict(keys=keys,run=run,expires=now+60*MINUTES-180))
    with ThreadPoolExecutor(NODES) as pool:
        list(pool.map(launch,keys))


def node(shard):
    fleet=vm.read(POINTER)
    key=fleet["keys"][shard]
    folder,plan=vm._load(vm.ROOT,key)
    job=vm.read(folder/"job.json")
    check(job["key"]==key and job["decision"]=="approved" and job["state"]=="running"
          and plan["queue_node"] and plan["shard"]==shard and plan["run"]==fleet["run"]
          and job["expires"]-180==fleet["expires"] and time.time()<fleet["expires"])
    shift.check(folder,10**9)
    return folder,plan,job


def identify(plan,job):
    check(vm._instance(plan,"describe","--format=value(id)",timeout=20)==job["instance_id"])


def exchange(shard,state=None):
    folder,plan,job=node(shard)
    if state is not None:
        check(state["run"]==plan["run"] and set(state)=={"run","revision","ready","done","reviewable","reviewed","stop"})
        safe=folder/"offered.json"
        if not safe.exists() or vm.read(safe)!=state:
            identify(plan,job)
            path=folder/"queue-state.json"
            vm.save(path,state)
            vm._instance(plan,"add-metadata","--metadata-from-file=queue-state="+str(path),timeout=45)
            vm.save(safe,state)
    raw=vm._instance(plan,"get-serial-port-output","--port=1","--start=-45000",timeout=20)
    for line in reversed(raw.splitlines()):
        if not line.startswith("LAB_QUEUE_V1 "):
            continue
        try:
            frame=sync.unpack(line.split(" ",1)[1])
            if (frame["run"]==plan["run"] and frame["shard"]==shard
                    and job["started"]<=frame["at"] and -3<=time.time()-frame["at"]<=35
                    and type(frame["revision"]) is int and type(frame["stopped"]) is bool
                    and frame["producers"]==([] if frame["stopped"] else list(range(shard,30,2)))
                    and all(isinstance(frame[k],list) and len(frame[k])<=limit
                            and all(type(i) is int and 0<=i<120 and (i//4)%2==shard for i in frame[k])
                            for k,limit in (("derive",60),("verify",15)))):
                vm.save(folder/"queue-ack.json",frame)
                return frame
        except (KeyError,ValueError,TypeError,zlib.error):
            continue
    return None


if __name__=="__main__":
    provision()
