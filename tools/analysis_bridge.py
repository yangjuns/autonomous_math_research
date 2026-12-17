"""Bridge opaque cloud queue IDs to one frozen grant. All reasoning runs remotely."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import fcntl
import os
import sqlite3
import subprocess
import time

import funding
from lab import shift
from tools import analysis_grant as grant, analysis_questions as protocol
from tools import analysis_fleet as fleet, analysis_status, growth_study
from tools.lease_queue import CAPACITY

STAGES=("propose","derive","verify")


def read_ledger(folder):
    with closing(sqlite3.connect((folder/"trial"/"lab.db").as_uri()+"?mode=ro", uri=True)) as db:
        return {op:(result,cost,breach) for op,result,cost,breach in
                db.execute("SELECT id,result,cost,breach FROM model_calls")}


def reconcile(folder, previous, now, rejected):
    """Canonical admission order and all predecessor checks are local and reproducible."""
    ledger=read_ledger(folder)
    lookup={(stage,i):ledger.get(grant.operation(i,stage))
            for stage in STAGES for i in range(30 if stage=="propose" else 120)}
    def terminal(stage,i):
        entry=lookup[stage,i]
        return entry and (entry[0] or entry[1] is not None or entry[2])
    ready=set(previous["ready"])
    for j in range(30):
        if not terminal("propose",j):
            continue
        try:
            questions=protocol.proposals(protocol.result(folder,j,"propose"))
        except (OSError,ValueError,KeyError,TypeError):
            continue
        for k,q in enumerate(questions):
            i=4*j+k
            if i in ready:
                continue
            link=folder/"admission"/protocol.fingerprint(q)
            expected=dict(i=i,grant=folder.name)
            if not link.exists():
                funding.save(link,expected)
            if funding.read(link)==expected:
                ready.add(i)
    done={i for i in ready if terminal("derive",i) or ("derive",i) in rejected}
    reviewable=set(previous["reviewable"])
    for i in done-reviewable:
        try:
            grant._body(i,"verify",folder)
        except (ValueError,OSError,KeyError,TypeError,IndexError):
            continue
        reviewable.add(i)
    reviewed={i for i in reviewable if terminal("verify",i) or ("verify",i) in rejected}
    finished=all(terminal("propose",j) for j in range(30)) and ready==done and reviewed==reviewable
    stopped=(finished or any(row[2] for row in ledger.values()) or growth_study._stopped()
             or now>=funding.read(folder/"fleet.json")["expires"]-grant.RATE.timeout-45)
    state=dict(previous,ready=sorted(ready),done=sorted(done),reviewable=sorted(reviewable),
               reviewed=sorted(reviewed),stop=bool(stopped))
    if state!=previous:
        state["revision"]+=1
    return state,lookup


def poll(shard,state):
    try:
        return fleet.exchange(shard,state)
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError) as exc:
        print("shard unavailable",shard,type(exc).__name__,flush=True)
        return None


def bridge(folder, cfg):
    output=folder/"queue-state.json"
    admissions=folder/"admission"
    admissions.mkdir(mode=0o700,exist_ok=True)
    previous=funding.read(output) if output.exists() else dict(
        run=cfg["run"],revision=0,ready=[],done=[],reviewable=[],reviewed=[],stop=False)
    if previous["run"]!=cfg["run"] or previous["stop"]:
        return
    in_flight={}
    rejected=set()
    record=folder/"dispatch-blocks.json"
    if record.exists():
        rejected={tuple(x) for x in funding.read(record)}
    with ThreadPoolExecutor(grant.WORKERS) as calls, ThreadPoolExecutor(2) as nodes:
        while time.time()<cfg["expires"]:
            for op,future in list(in_flight.items()):
                if future.done():
                    in_flight.pop(op)
                    reply=future.result()
                    if reply["state"]=="blocked":
                        rejected.add(op)
                        funding.save(record,sorted(rejected))
                    print(op[0],op[1],reply["state"],flush=True)
            state,lookup=reconcile(folder,previous,time.time(),rejected)
            if not output.exists() or state!=previous:
                funding.save(output,state)
                print("revision",state["revision"],"admitted",len(state["ready"]),"drafts ended",
                      len(state["done"]),"reviews ended",len(state["reviewed"]),"stop",state["stop"],flush=True)
            previous=state
            frames=list(nodes.map(lambda n:poll(n,state),range(2)))
            if state["stop"]:
                # Keep running calls alive through settlement. No new dispatch after a stop.
                if all(frame and frame["stopped"] for frame in frames) or not in_flight:
                    break
                time.sleep(4)
                continue
            active=sum(bool(row and not row[0] and row[1] is None and not row[2]) for row in lookup.values())
            slots=max(0,grant.WORKERS-active-sum(not lookup[k] for k in in_flight))
            for kind,eligible in (("verify","reviewable"),("derive","ready")):
                for frame in frames:
                    if not frame or frame["stopped"] or frame["revision"]>state["revision"]:
                        continue
                    for i in frame[kind]:
                        op=(kind,i)
                        if (slots<=0 or i not in state[eligible] or op in in_flight or op in rejected
                                or lookup[op] or growth_study._stopped()):
                            continue
                        in_flight[op]=calls.submit(grant.call,i,kind)
                        slots-=1
            time.sleep(5)
    # An archived terminal packet is informational and cannot restart this job.
    funding.save(folder/"bridge-end.json",dict(at=time.time(),stats=analysis_status.summary(time.time())))


def main():
    key=funding.read(shift.LAB/grant.POINTER)
    folder,plan=funding.load(shift.LAB/"funding",key)
    config=funding.read(folder/"fleet.json")
    if config!=funding.read(fleet.POINTER) or int(config["expires"])!=plan["expires"]:
        raise ValueError("fleet mismatch")
    with (folder/"bridge.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        bridge(folder,config)


if __name__=="__main__":
    main()
