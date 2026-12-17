"""One pinned public build, with a separate receipt and no proof credit."""
import argparse
import os
from pathlib import Path
import re
import secrets
import subprocess
import time

import budget_policy
import cloud_trial as vm
from lab import mission, shift
from lab.providers import parse
from lab.store import digest, encode
from tools import growth_study
from tools.cloud_verification import POINTER as SOURCE_PROJECT

POINTER = vm.ROOT / "frege-baseline.json"
SCRIPT = vm.BASE / "deploy/cloud-frege-baseline.sh"
PARSER = Path(__file__).with_name("frege_receipt.py")
COMMIT = "28f4fcd20026866803f4dd465e23a21c1c88f4e0"
LEAN = "0a0a3208617e9eab92f1041efa83ad94d405e69d172fb654a62dbfa9fbc5313b"
MATHLIB = "69552756cd8a2d2d48763cf7279fd814d6a1224d"
MANIFEST = "2dd09996436a7951f11d1747f48c8cf813fd2f07d224019728c2d8d775655d10"
MINUTES = 150
CAP = 3
SCOPE = dict(goal="P vs NP",
             question="同一宽三公式与模计数有界深度 Frege 句法的公开下界及实例条件，能否在锁定依赖的独立云机重编？",
             connection="先校验受限下界的原始形式化对照。一般分离还需对每个可靠完全命题证明系统排除多项式证长上界。",
             stop="仅复编原始文件。版本或公理不合、任一审计缺失、时间到或人工停止即收回，不认定新指数。")


def check(ok, message):
    if not ok:
        raise ValueError(message)


REPLAY_POINTER = vm.ROOT / "frege-replay.json"
REPLAY_SCRIPT = vm.BASE / "deploy/cloud-frege-replay.sh"
FAILED_BUILD = "5686c4f7f02e7ed487a002e0943cde24d0239d967b81dc3bc0f8052696a91319"
FAILED_EVENTS = "07b94d21d53313a6015b2860ec676aa7a0066b5ce76fa560d024b7a9f7c95d5a"


def failed_build():
    """Bind the direct compiler job to a single closed Lake job, with no retries."""
    check(vm.read(POINTER) == FAILED_BUILD, "unknown predecessor")
    folder, plan = vm._load(vm.ROOT, FAILED_BUILD)
    job = vm.read(folder/"job.json")
    events = (folder/"events.json").read_bytes()
    check(plan.get("frege_baseline") is True and plan["commit"] == COMMIT
          and job["key"] == FAILED_BUILD and job["decision"] == "approved"
          and job["state"] == "failed" and job["cleanup"] == "deleted" and job["ended"]
          and not os.path.lexists(folder/"receipt.json") and digest(events) == FAILED_EVENTS
          and parse(events)[-1] == f"FREGE_BUILD {plan['run']} ERROR BUILD:96:1",
          "predecessor evidence changed")
    return dict(failed_build=FAILED_BUILD, failed_events_sha256=FAILED_EVENTS)


INTERFACE_POINTER = vm.ROOT / "frege-interface.json"
INTERFACE_SCRIPT = vm.BASE / "deploy/cloud-frege-interface.sh"
INTERFACE_PARSER = Path(__file__).with_name("frege_interface.py")
GRAPH = "51ffdbcee2b83c8edbc0b9e4b465bece091ffe34c1b0fba7a865d3c8a8dcfc56"
FAILED_BOOT = "36225a405941a3e9d1055f5c020e584a3e273be2b729626755d723404958ab3a"
BOOT_REPORT = "82cf6cb95f37cbbe57f1a586f07720c39bf4f05893c8ba549cab922ae96fa945"
JOBS = {"baseline": (POINTER, SCRIPT), "replay": (REPLAY_POINTER, REPLAY_SCRIPT),
        "interface": (INTERFACE_POINTER, INTERFACE_SCRIPT)}


def closed_predecessors(mode):
    if mode == "baseline":
        return {}
    earlier = failed_build()
    if mode == "replay":
        return earlier
    check(mode == "interface" and vm.read(REPLAY_POINTER) == FAILED_BOOT, "unknown interface job")
    folder, plan = vm._load(vm.ROOT, FAILED_BOOT)
    job = vm.read(folder/"job.json")
    raw = (folder/"startup-failure.json").read_bytes()
    check(digest(raw) == BOOT_REPORT and plan.get("frege_replay") is True
          and earlier.items() <= plan.items() and job["key"] == FAILED_BOOT
          and job["decision"] == "approved" and job["state"] == "failed"
          and job["cleanup"] == "deleted" and job["ended"]
          and not os.path.lexists(folder/"receipt.json")
          and parse(raw)["instance_id"] == job["instance_id"]
          and parse(raw)["script_sha256"] == plan["script_sha256"], "boot report changed")
    return dict(earlier, failed_boot=FAILED_BOOT, boot_sha256=BOOT_REPORT)


def identity(mode="baseline"):
    files = [JOBS[mode][1], PARSER, Path(__file__), Path(vm.__file__)]
    if mode == "interface":
        files.append(INTERFACE_PARSER)
    return {f.name: digest(f.read_bytes()) for f in files}


def verifier(mode):
    if mode == "interface":
        from tools.frege_interface import verify
    else:
        from tools.frege_receipt import verify
    return verify


def preflight(mode="baseline"):
    pointer, script = JOBS[mode]
    controller = identity(mode)
    text = script.read_text()
    check(all(t in text for t in (COMMIT, LEAN, MATHLIB, MANIFEST)), "missing source pin")
    check(all(text.count(t) == 1 for t in ("__RUN__", "__EXPIRES__")), "template fields")
    subprocess.run(["bash", "-n"], input=text, text=True, check=True)
    check(callable(verifier(mode)), "no collector")
    live = shift.active()
    check(not growth_study._stopped() and live and time.time()+MINUTES*60+240 < live["end"]
          and not shift._over_limit(live, CAP*10**9), "not within shift")
    check(not os.path.lexists(pointer), "build already issued")
    parent = vm.read(SOURCE_PROJECT)
    folder, base = vm._load(vm.ROOT, parent)
    job = vm.read(folder/"job.json")
    invoice = "cloud-trial/"+parent
    check(live["verification_30cpu"]["invoice"] == invoice and live["claims"][invoice] == 40*10**9
          and job["decision"]=="approved" and job["key"]==parent
          and base.get("verification") is True and Path(base["cli"]).is_absolute()
          and Path(base["cli"]).is_file() and os.access(base["cli"], os.X_OK), "invalid cloud source")
    review = mission.PROOF.read_bytes()
    scope = dict(SCOPE, reviewed_at=mission.focus(0, parse(review))["reviewed_at"])
    basis = dict(project_source=parent, controller=controller, proof_scope=scope, review_sha256=digest(review),
                 source="https://github.com/CAIMEOX/AC0P-Frege", commit=COMMIT,
                 lean_archive_sha256=LEAN, mathlib_rev=MATHLIB, manifest_sha256=MANIFEST,
                 budget_usd=CAP, estimate_usd=1.20, minutes=MINUTES, disk_gb=60,
                 machine="n2-custom-8-32768", zone="us-central1-a", frege_baseline=True,
                 summary="只核对作者公开 Lean 基线，双审计，隔离编译，自动清除。")
    basis.update(closed_predecessors(mode), mode=mode)
    if mode == "replay":
        basis.update(frege_replay=True,
                     summary="公开基线的传递依赖闭包检查，断网直接调用 Lean 编译并比对两份公理报告。")
        scope.update(question="48 份公开 Lean 源文件能否从已核对的依赖闭包直接编译并重现两份审计？",
                     stop="仅验证同一公开版本。闭包、源码摘要、审计、时限任一不符即回收并保留诊断。")
    if mode == "interface":
        check(GRAPH in text and "INTERFACE_SHA" in text and "ModFrege.Ports.logarithmic" in text,
              "missing interface check")
        basis.update(frege_interface=True, graph_sha256=GRAPH,
                     summary="核验公开条件下界的形式参数、依赖公理和两项原作者审计。")
        scope.update(question="公开的 lower 与 logarithmic 具体需要哪几项参数和公理，是否允许更换半径？",
                     stop="单台独立云机。接口冲突、启动失败、输出缺失或超时即收回。无新证明信用。")
    check(mission.related(basis, parse(review)), "stale scope")
    return basis


def create(folder, plan):
    shift.check(folder, CAP*10**9)
    mode = plan["mode"]
    pointer, _ = JOBS[mode]
    check(closed_predecessors(mode).items() <= plan.items(), "missing predecessor")
    check(mission.admissible(folder) and identity(mode)==plan["controller"]
          and not growth_study._stopped() and time.time()<plan["expires"], "admission changed")
    job = vm.read(folder/"job.json")
    check(vm.read(pointer)==folder.name and vm._load(vm.ROOT,folder.name)==(folder,plan)
          and job["key"]==folder.name and job["decision"]=="approved" and job["state"]=="starting"
          and job["authorized_usd"]==plan["budget_usd"]==CAP, "order mismatch")
    startup = folder / "startup.sh"
    with startup.open("xb") as out:
        out.write(plan["script"].encode())
    check(digest(startup.read_bytes()) == plan["script_sha256"], "startup changed")
    data = parse(vm._instance(
        plan, "create", "--machine-type="+plan["machine"], "--provisioning-model=STANDARD",
        "--image-family=ubuntu-2404-lts-amd64", "--image-project=ubuntu-os-cloud",
        "--boot-disk-type=pd-balanced", "--boot-disk-size=60GB", "--boot-disk-auto-delete",
        "--tags=research-lab-vm-private-ssh", "--no-service-account", "--no-scopes", "--no-restart-on-failure",
        "--metadata=block-project-ssh-keys=TRUE,serial-port-enable=FALSE",
        "--metadata-from-file=startup-script="+str(startup),
        "--max-run-duration="+str(MINUTES)+"m", "--instance-termination-action=DELETE",
        "--format=json(name,id)", timeout=220))
    if isinstance(data, list):
        data, = data
    check(data["name"] == plan["name"] and re.fullmatch(r"[0-9]+", str(data["id"])), "instance identity")
    return str(data["id"])


def boot_failure(log):
    """The guest can exit before reporting a terminal frame, including after START."""
    return next((line for line in log.splitlines() if re.search(
        r'google_metadata_script_runner\[\d+\]: Script "startup-script" failed with error: exit status [1-9][0-9]*$',
        line)), None)


def collect(folder, plan, job):
    verify = verifier(plan["mode"])
    run = plan["run"]
    prefix = "FREGE_BUILD " + run + " "
    lines = {}
    traces = {}
    trace_prefix = "FREGE_TRACE " + run + " "
    errors = 0
    while time.time() < plan["expires"] and not growth_study._stopped():
        try:
            check(vm._instance(plan, "describe", "--format=value(id)", timeout=18) ==
                  job["instance_id"], "changed instance")
            log = vm._instance(plan, "get-serial-port-output", "--port=1", "--start=0", timeout=24)
            errors = 0
        except (OSError, subprocess.SubprocessError):
            errors += 1
            if errors >= 8:
                raise
            time.sleep(12)
            continue
        for line in log.splitlines():
            if line.startswith(trace_prefix):
                label = line[len(trace_prefix):]
                if re.fullmatch("[A-Z0-9_]{1,48}", label) and label not in traces and len(traces) < 80:
                    traces[label] = time.time()
                    vm.save(folder / "trace.json", traces)
                    print("trace", label, flush=True)
                continue
            if not line.startswith(prefix) or line in lines:
                continue
            check(line.isascii() and len(line) <= 2048 and len(lines) < 1100, "receipt limit")
            stage = line[len(prefix):].split(" ", 1)[0]
            lines[line] = time.time()
            if stage not in ("DATA", "DIAG", "INTERFACE"):
                print(stage if re.fullmatch("[A-Z_]+", stage) else "unknown", flush=True)
        if lines:
            vm.save(folder/"events.json", list(lines))
        failure = boot_failure(log)
        if failure:
            vm.save(folder/"startup-failure.json",dict(at=time.time(), script_sha256=plan["script_sha256"],
                    serial_sha256=digest(log.encode()), provider_line=failure, instance_id=job["instance_id"]))
            raise ValueError("startup failed")
        if not lines and time.time() > job["started"] + 480:
            raise TimeoutError("no boot evidence")
        if lines:
            if any(line.startswith(prefix+"ERROR ") for line in lines):
                raise ValueError("remote stage failed")
            if any(line.startswith(prefix+"OK ") for line in lines):
                receipt = verify(list(lines), run)
                check(vm._instance(plan,"describe","--format=value(id)",timeout=18)==job["instance_id"]
                      and time.time() < plan["expires"] and not growth_study._stopped(),
                      "stopped or changed instance")
                vm.save(folder/"receipt.json", dict(receipt, plan_sha256=job["key"],
                                                   instance_id=job["instance_id"], received=time.time(),
                                                   events_sha256=digest(encode(list(lines)))))
                return
        time.sleep(15)
    raise TimeoutError("stopped or expired")


def launch(expected, mode="baseline"):
    pointer, script = JOBS[mode]
    with vm._lock(vm.ROOT):
        basis = preflight(mode)
        check(digest(encode(basis))==expected, "unreviewed inputs")
        _, base = vm._load(vm.ROOT, basis["project_source"])
        check(base.get("verification") is True and Path(base["cli"]).is_file(), "project unavailable")
        start = time.time()
        run = secrets.token_hex(16)
        expires = int(start) + MINUTES*60 - 180
        template = script.read_bytes()
        check(digest(template)==basis["controller"][script.name], "changed template")
        text = template.decode().replace("__RUN__",run).replace("__EXPIRES__",str(expires))
        plan = dict(basis, run=run, cli=base["cli"], project=base["project"],
                    name="math-trial-frege-"+run[:16], expires=expires, script=text,
                    script_sha256=digest(text.encode()))
        key = digest(encode(plan))
        approved = budget_policy.receipt(dict(plan,state="pending"),cloud=True)
        folder = vm.ROOT/key
        folder.mkdir(mode=0o700)
        vm.save(folder/"plan.json",plan)
        shift.claim(folder,CAP*10**9)
        job = dict(approved, key=key, time=start, started=start, decision="approved",
                   state="starting", cleanup="automatic", expires=start+MINUTES*60)
        vm.save(folder/"job.json",job)
        vm.save(pointer,key)
    print("authorized",key[:12],flush=True)
    try:
        job["instance_id"] = create(folder,plan)
        job["state"] = "running"
        vm.save(folder/"job.json",job)
        print("created",key[:12],flush=True)
        collect(folder,plan,job)
        job["state"] = "done"
    except Exception as exc:
        # A transport failure does not authorize another creation.
        job.update(state="failed",reason=type(exc).__name__)
        if not job.get("instance_id"):
            try:
                info = parse(vm._instance(plan,"describe","--format=json(id,name,metadata.items)",timeout=20))
                attrs = info.get("metadata",{}).get("items",[])
                if (info.get("name")==plan["name"] and re.fullmatch(r"[0-9]+",str(info.get("id"))) and
                        any(a.get("key")=="startup-script" and a.get("value")==text for a in attrs)):
                    job["instance_id"] = str(info["id"])
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
        raise RuntimeError("baseline unavailable, inspect local stage record") from None
    finally:
        vm._cleanup(plan,job)
        job["ended"] = time.time()
        vm.save(folder/"job.json", job)
        print(job["state"],job["cleanup"],flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launch",metavar="REVIEW_SHA256")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--replay", dest="mode", action="store_const", const="replay")
    options.add_argument("--interface", dest="mode", action="store_const", const="interface")
    parser.set_defaults(mode="baseline")
    args = parser.parse_args()
    if args.launch is None:
        basis = preflight(args.mode)
        print(digest(encode(basis)),basis["controller"])
    else:
        launch(args.launch,args.mode)
