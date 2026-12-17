"""Stage a single upgrade on an idle, existing lease. Never launch or extend a VM."""
import json
from pathlib import Path
import subprocess
import time

import cloud_trial as vm
from lab import shift
from tools import proof_pool_sync as mirror, proof_pool_worker as lean, proof_service
from tools import verification_sync as sync
from tools.install_proof_pool import require
from tools.proof_tasks import Catalog


def prepare(folder, job):
    first = folder / "whole-statements"
    second = folder / "subgoals"
    old = vm.read(second / "proof-pool.json")
    root = vm.read(first / "proof-pool.json")
    parents = lean.discover((vm.BASE / "milestones").resolve())
    a = vm.read(first / "proof-receipts.json")
    b = vm.read(second / "proof-receipts.json")
    require(root["instance"] == old["instance"] == job["instance_id"]
            and old["parent_run"] == root["run"] and old["expires"] == job["expires"]
            and old["source"] == lean.ident((second / "worker.py").read_bytes()),
            "different parent deployment")
    require(mirror.verify(a, root, parents, time.time())["drained"], "open statement")
    prior = mirror.verify(b, old, lean.next_jobs(parents, a["ended"]), time.time())
    require(prior["drained"] and not prior["failed"] and prior["found"] == prior["checked"],
            "unsettled work")
    items = Catalog(parents, a["ended"], b["ended"]).base
    require(len({t["group"] for t in items.values()}) == len(sync.FILES), "incomplete sources")
    base = Path(lean.__file__).parent
    payload = ""
    for name in proof_service.MODULES:
        source = (base / (name + ".py")).read_text()
        compile(source, name, "exec")
        require(source.endswith("\n") and "\nPY_END\n" not in source, "invalid payload")
        payload += f'cat > "$dest/tools/{name}.py" <<\'PY_END\'\n{source}PY_END\n'
    template = (vm.BASE / "deploy/cloud-proof-queue.sh").read_text()
    bundle = proof_service.source_hash(base)
    cfg = dict(run=lean.ident((old["run"]+bundle+template).encode()), instance=job["instance_id"], maintenance=True,
               bundle=bundle, source=lean.ident(Path(lean.__file__).read_bytes()),
               seats=lean.SEATS, expires=job["expires"], count=len(items),
               whole_run=root["run"], parent_run=old["run"])
    script = template.replace("__BUNDLE__",payload).replace("__CONFIG__",json.dumps(cfg))
    subprocess.run(["bash","-n"], input=script, text=True, check=True)
    return cfg, script


def install():
    key = vm.read(sync.POINTER)
    folder, plan = vm._load(vm.ROOT, key)
    job = vm.read(folder / "job.json")
    shift.check(folder, int(plan["budget_usd"] * 10**9))
    require(job["key"] == key and job["state"] == "running" and plan.get("verification")
            and job["decision"] == "approved" and job["expires"] > time.time()+900, "stale lease")
    cfg, script = prepare(folder, job)
    previous = folder / "subgoals"
    target = folder / "queue-startup.sh"
    expected = (previous / "proof-startup.sh").read_text()

    def call(command, *args):
        return vm._instance(plan, command, *args, timeout=75)

    def startup():
        data = json.loads(call("describe","--format=json(id,status,metadata.items)"))
        require(str(data["id"]) == job["instance_id"] and data["status"] == "RUNNING", "wrong VM")
        return next(x["value"] for x in data["metadata"]["items"] if x["key"] == "startup-script")

    def guard():
        require(vm.read(sync.POINTER) == key and vm.read(folder / "job.json") == job
                and shift.active() and not any((shift.LAB / path).exists() for path in
                ("STOP","stop","night-watch/STOP","night-watch/stop")), "stopped")
        require(all((folder / name).read_bytes() == (previous / name).read_bytes() for name in
                    ("proof-pool.json","proof-receipts.json","proof-startup.sh")), "another deployment")

    with vm._lock(folder):
        guard()
        require(startup() == expected, "metadata changed")
        raw = call("get-serial-port-output","--port=1")
        now = time.time()
        latest = sync.records(raw, job["started"], now)
        health = latest.get("INSTITUTE_CHECK")
        proof = latest.get("INSTITUTE_V1")
        require(proof and health and proof["stage"] == "patrol" and proof["active"] == 0
                and proof["unexplained"] == 0 and sync.check(proof,job["started"],now)["passed"] == 8
                and vm.read(folder / "rollup.json")["results"] == proof["results"]
                and all(0 <= now-x["at"] < 180 for x in (health,proof)), "other workload or no fresh patrol")
        last = mirror.read_message(raw, cfg["parent_run"])
        require(last == vm.read(previous / "proof-receipts.json") and last["drained"], "missing terminal receipt")
        guard()
        target.write_text(script)
        call("add-metadata","--metadata-from-file=startup-script="+str(target))
        require(startup() == script, "metadata not confirmed")
        guard()
        vm.save(folder / "proof-pool.json", dict(cfg,start=now))
        # SSH is disabled. Both read-only patrols resume at boot. All prior outputs are archived.
        call("reset")
        print("boot requested", cfg["count"], cfg["seats"])


if __name__ == "__main__":
    install()
