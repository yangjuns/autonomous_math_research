"""Single-use, time-limited Mathlib compiler. No instance is created on import."""

import os
import re
import secrets
import subprocess
import time

import budget_policy
import cloud_trial as vm
from lab import shift
from lab.providers import parse
from lab.store import digest, encode
from tools import growth_study as study
from tools.cloud_verification import POINTER as VERIFICATION

POINTER = vm.ROOT / "analysis-mathlib.json"
MINUTES = 150
CAP_USD = 2
MACHINE = "n2-custom-8-32768"
MATHLIB = "c44e0c8ee63ca166450922a373c7409c5d26b00b"
WORKER_ATTRIBUTE = "analysis-worker"
MAX_WORKER_BYTES = 192 * 1024


def _check(ok):
    if not ok:
        raise ValueError("invalid or expired Mathlib VM authorization")


def _plan(base, run, start, worker_sha256):
    _check(isinstance(worker_sha256, str) and re.fullmatch("[0-9a-f]{64}", worker_sha256))
    _check(re.fullmatch("[0-9a-f]{32}", run) and base["verification"] is True)
    expires = int(start) + MINUTES * 60 - 180
    script = (vm.BASE / "deploy/cloud-analysis-lean.sh").read_text()
    for marker, value in (("__RUN__", run), ("__EXPIRES__", str(expires)),
                          ("__WORKER_SHA256__", worker_sha256), ("__MATHLIB_REV__", MATHLIB)):
        _check(script.count(marker) == 1)
        script = script.replace(marker, value)
    subprocess.run(["bash", "-n"], input=script, text=True, check=True)
    return dict(agents=True, analysis_mathlib=True, run=run, expires=expires,
                cli=base["cli"], project=base["project"], name="analysis-lean-" + run[:16],
                zone="us-central1-a", machine=MACHINE, minutes=MINUTES, disk_gb=60,
                budget_usd=CAP_USD, estimate_usd=1.20, mathlib_rev=MATHLIB,
                worker_sha256=worker_sha256, script=script, script_sha256=digest(script.encode()),
                summary="实分析 Lean 4.19.0 与 Mathlib v4.19.0 隔离编译。8 核、32 GiB、60 GB 启动盘。"
                        "只接收预先登记的校验程序，150 分钟自动删除，无模型 API 费用。")


def _create(folder, plan):
    # The shared trial creator fixes the boot disk at 10 GB, too small for the cache.
    shift.check(folder, CAP_USD * 10**9)
    _check(not study._stopped() and time.time() < plan["expires"])
    startup = folder / "startup.sh"
    startup.write_bytes(plan["script"].encode())
    response = parse(vm._instance(
        plan, "create", "--machine-type=" + plan["machine"], "--provisioning-model=STANDARD",
        "--image-family=ubuntu-2404-lts-amd64", "--image-project=ubuntu-os-cloud",
        "--boot-disk-type=pd-balanced", f"--boot-disk-size={plan['disk_gb']}GB",
        "--boot-disk-auto-delete", "--no-service-account", "--no-scopes", "--no-restart-on-failure",
        "--metadata=block-project-ssh-keys=TRUE,serial-port-enable=FALSE",
        "--metadata-from-file=startup-script=" + str(startup),
        f"--max-run-duration={plan['minutes']}m", "--instance-termination-action=DELETE",
        "--format=json(name,id)", timeout=240,
    ))
    if isinstance(response, list):
        (response,) = response
    instance = str(response["id"])
    _check(response["name"] == plan["name"] and re.fullmatch("[0-9]+", instance))
    return instance


def provision(worker_sha256):
    """Freeze one worker digest before billing. A consumed pointer cannot be relaunched."""
    with vm._lock(vm.ROOT):
        start = time.time()
        allowance = shift.active()
        _check(not os.path.lexists(POINTER) and not study._stopped()
               and allowance and start + MINUTES * 60 < allowance["end"])
        _, base = vm._load(vm.ROOT, vm.read(VERIFICATION))
        plan = _plan(base, secrets.token_hex(16), start, worker_sha256)
        receipt = budget_policy.receipt(dict(plan, state="pending"), cloud=True)
        key = digest(encode(plan))
        folder = vm.ROOT / key
        folder.mkdir(mode=0o700)
        vm.save(folder / "plan.json", plan)
        shift.claim(folder, CAP_USD * 10**9)
        job = dict(receipt, key=key, time=start, started=start, decision="approved",
                   state="starting", cleanup="automatic", expires=start + MINUTES * 60)
        vm.save(folder / "job.json", job)
        vm.save(POINTER, key)
    instance = _create(folder, plan)
    vm.save(folder / "job.json", dict(job, instance_id=instance, state="running"))
    return key


def node():
    key = vm.read(POINTER)
    folder, plan = vm._load(vm.ROOT, key)
    job = vm.read(folder / "job.json")
    _check(job["key"] == key and job["decision"] == "approved" and job["state"] == "running"
           and plan["analysis_mathlib"] is True and plan["machine"] == MACHINE
           and plan["minutes"] == MINUTES and plan["mathlib_rev"] == MATHLIB
           and job["authorized_usd"] == plan["budget_usd"] == CAP_USD
           and job["started"] <= time.time() < plan["expires"] == int(job["expires"]) - 180
           and job["expires"] == job["started"] + MINUTES * 60
           and re.fullmatch("[0-9]+", job["instance_id"]))
    shift.check(folder, CAP_USD * 10**9)
    return folder, plan, job


def identify(plan, job):
    """Recheck the live instance ID before a controller writes any per-VM metadata."""
    _check(vm._instance(plan, "describe", "--format=value(id)", timeout=20) == job["instance_id"])
