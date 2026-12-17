"""Pin the compiler image, then verify the live worker using a fixed, unscored check."""
from pathlib import Path
import time
import subprocess

import funding
from lab.store import digest,encode
from tools import analysis_mathlib_vm as host, analysis_lean_worker as worker, analysis_lean_daemon as daemon
import base64, zlib, fcntl
from lab.providers import parse

SMOKE = "import Mathlib\ntheorem candidate (x : ℝ) : x = x := by\n  rfl\n"
SMOKE_ID = digest(SMOKE.encode())


def bundle():
    contents = Path(worker.__file__).read_text()
    source = ("import sys, types\n"
              "module = types.ModuleType('analysis_lean_worker')\n"
              "sys.modules[module.__name__]=module\n"
              f"exec(compile({contents!r},'analysis_lean_worker.py','exec'),module.__dict__)\n"
              + Path(daemon.__file__).read_text())
    compile(source,"worker.py","exec")
    raw = source.encode()
    if len(raw)>host.MAX_WORKER_BYTES or not worker.validate(SMOKE):
        raise ValueError("worker preflight failed")
    return raw


def send(folder,plan,job,items,source=None):
    frame = dict(run=plan["run"],items=[dict(id=k,source=v) for k,v in items.items()])
    if daemon.inbox(frame,plan["run"]) != items or len(encode(frame)) > daemon.MAX_BYTES:
        raise ValueError("invalid frame")
    host.identify(plan,job)
    inbox = folder/"inbox.json"
    funding.save(inbox,frame)
    args = ["analysis-lean-inbox="+str(inbox)]
    if source is not None:
        if digest(source) != plan["worker_sha256"]:
            raise ValueError("worker integrity failure")
        path = folder/"worker.py"
        path.write_bytes(source)
        args.append(host.WORKER_ATTRIBUTE+"="+str(path))
    host.vm._instance(plan,"add-metadata","--metadata-from-file="+",".join(args),timeout=60)
    funding.save(folder/"offered-lean.json",dict(at=time.time(),run=plan["run"],ids=list(items)))


def install():
    raw=bundle()
    host.provision(digest(raw))
    folder,plan,job=host.node()
    send(folder,plan,job,{SMOKE_ID:SMOKE},source=raw)
    print("Mathlib compiler provisioned. Waiting for sandbox self-test.",flush=True)


def receive(plan):
    raw=host.vm._instance(plan,"get-serial-port-output","--port=1","--start=-55000",timeout=25)
    for line in reversed(raw.splitlines()):
        if not line.startswith("ANALYSIS_LEAN_RESULT "):
            continue
        decoder=zlib.decompressobj()
        raw=decoder.decompress(base64.b64decode(line.split(" ",1)[1],validate=True),65536)
        if not decoder.eof or decoder.unused_data:
            raise ValueError("bad worker frame")
        data=parse(raw)
        if data["run"]!=plan["run"] or not -4 <= time.time()-data["at"]<=40:
            continue
        if not all(daemon.valid(r,k) for k,r in data["done"].items()):
            raise ValueError("invalid compiler frame")
        return data
    return None


def poll():
    from tools import analysis_stream_grant as grant
    from lab import shift
    folder,plan,job=host.node()
    work=shift.LAB/"funding"/funding.read(shift.LAB/grant.POINTER)
    allowed=funding.read(work/"decision.json")
    if allowed["state"]!="approved" or allowed["key"]!=work.name:
        raise ValueError("missing approval")
    records=work/"compile"
    records.mkdir(mode=0o700,exist_ok=True)
    heartbeat=folder/"smoke.json"
    ops={grant.operation(i,s):(i,s) for i in range(grant.END_ID) for s in ("formalize","repair")}
    valid={}
    checked=set()
    with (work/"compiler.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while time.time() < plan["expires"]-240 and not grant.study._stopped():
            try:
                data=receive(plan)
                if not data:
                    time.sleep(6)
                    continue
                offered=funding.read(folder/"offered-lean.json")
                for key,receipt in data["done"].items():
                    if key not in offered["ids"] or offered["run"]!=plan["run"]:
                        continue
                    if key==SMOKE_ID and receipt["ok"] and not receipt["axioms"]:
                        funding.save(heartbeat,dict(at=data["at"],run=plan["run"],receipt=receipt))
                    elif key!=SMOKE_ID and not (records/key).exists():
                        funding.save(records/key,dict(grant=work.name,vm=folder.name,instance=job["instance_id"],
                                                    run=plan["run"],receipt=receipt,at=data["at"]))
                        print("compiler",receipt["reason"],receipt["builds"],flush=True)
                if heartbeat.exists() and funding.read(heartbeat)["run"]==plan["run"]:
                    ledger=grant.protocol.ledger(work)
                    for op in ops.keys() & ledger.keys() - checked:
                        if not ledger[op][1]:
                            continue
                        try:
                            src=grant.protocol.answer(work,*ops[op])
                            key=digest(src.encode())
                            if key!=SMOKE_ID and len(src)<=6000 and worker.validate(src):
                                valid[key]=src
                        except (ValueError,KeyError,IndexError,TypeError):
                            pass
                        checked.add(op)
                    waiting={k:v for k,v in valid.items() if not (records/k).exists()}
                    selected={k:waiting[k] for k in offered["ids"] if k in waiting}
                    for k,v in waiting.items():
                        if len(selected)>=8:
                            break
                        selected[k]=v
                    if set(selected)!=set(offered["ids"]):
                        send(folder,plan,job,selected)
            except (OSError,ValueError,subprocess.SubprocessError,KeyError,TypeError) as exc:
                print("compiler telemetry",type(exc).__name__,flush=True)
            time.sleep(6)


if __name__=="__main__":
    poll()
