"""Single-use GCE experiment. A matching one-use approval is required."""

import budget_policy
import fcntl
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from funding import read, save
from lab import shift
from lab.providers import parse
from lab.store import digest, encode

BASE = Path(__file__).resolve().parent
ROOT = BASE / ".lab/cloud-trial"
WORK = BASE / "tools/cloud_work.py"
BRANCH_WORK = BASE / "tools/cloud_branch_work.py"
ZONE = "us-central1-a"
MACHINE = "n2-highcpu-16"
MINUTES = 30
CONFIG = {"zone": ZONE, "machine": MACHINE, "minutes": MINUTES, "estimate_usd": 0.29}
BRANCH_CONFIG = dict(
    CONFIG,
    machine="n2-custom-30-30720",
    estimate_usd=0.57,
    budget_usd=0.60,
    summary=(
        "一台 30 vCPU、30 GiB 云主机，30 路并行，最多检查 1,536 张图。"
        "检验任意固定两个变量后，四种赋值是否都能避开宽度 7 的消解检查。"
        "找到首个候选或搜索满 24 分钟即停，由本机逐对复核。"
    ),
)


@contextmanager
def _lock(root):
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def _command(*args, timeout=30):
    result = subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=timeout,
        env=dict(os.environ, CLOUDSDK_CORE_DISABLE_PROMPTS="1"),
    )
    return result.stdout.decode("utf-8", "replace").strip()


def _startup(script, helper=None):
    # Send stdout directly to the serial device to avoid truncation by journald.
    prefix = (
        "#!/bin/bash\nset -eu\numask 077\n"
        "mkdir /var/lib/math-trial\ncd /var/lib/math-trial\n"
    )
    if helper is not None:
        prefix += "cat > cloud_work.py <<'END_OF_MATH_TRIAL'\n" + helper + "\nEND_OF_MATH_TRIAL\n"
    return prefix + (
        "cat > work.py <<'END_OF_MATH_TRIAL'\n" + script + "\nEND_OF_MATH_TRIAL\n"
        "timeout -k 10s 26m /usr/bin/python3 -I -u work.py > /dev/ttyS0\n"
    )


def _program(path):
    script = path.read_text()
    if not script.strip() or "END_OF_MATH_TRIAL" in script:
        raise ValueError("invalid workload")
    compile(script, path.name, "exec")
    return script


AGENT_FILES = {
    "install_reviewer.py": BASE / "install_reviewer.py",
    "vm_overlap.py": BASE / "tools/vm_overlap.py",
    "cloud_agents.py": BASE / "tools/cloud_agents.py",
}
AGENT_CONFIG = dict(
    BRANCH_CONFIG,
    agents=True,
    sessions=20,
    overlap=True,
    summary=(
        "20 个独立 Qwen3-4B 云端会话分别核验环长 12–16、掩码重量 2–5 的 20 组计数问题。"
        "每个会话根据反馈选择两组不同的四段布局，比较覆盖数与逐项相加的差距。"
        "此前五类样例未测这一问题，无同题云端基线。相同规模两轮全流程曾用约 229 秒，预计约 230 秒，不预设提速。"
        "30 vCPU、30 GiB，最多 40 次自托管推理，无付费模型 API。逐项复算，结果仅作有限对照。完成即回收，程序最多 26 分钟。"
    ),
)


REVIEWER_WORK = BASE / "tools/vm_reviewers.py"


def _reviewer_config():
    from tools.vm_reviewers import INPUT_IDS, LABELS

    labels = list(LABELS)
    if len(labels) != 20 or not all(isinstance(s, str) and s.strip() for s in labels):
        raise ValueError("expected 20 review labels")
    return dict(
        CONFIG, machine="n2-custom-14-14336", estimate_usd=0.27, budget_usd=0.32,
        agents=True, reviewers=True, sessions=20, problem_ids=list(INPUT_IDS), labels=labels,
        summary=(
            "验证审计部为 20 个方向各设一个独立 Qwen3-4B 云端验收会话。"
            "首轮检查交付风险，结合独立复核反馈再选处置。只核对处置过程，不自动验收数学结论。"
            "不含用户交办或隐私。无同题基线，预计将 20 次独立等待并行处理。"
            "14 vCPU、14 GiB，共两轮，最多 40 次自托管推理。完成即回收，30 分钟自动删除。"
        ),
    )


def _agent_script(*, reviewers=False):
    # The exact text shown on the approval page is passed as startup-script.
    script = """#!/bin/bash
set -eu
umask 077
exec > /dev/ttyS0
failure() { echo 'LAB_RESULT={"status":"inconclusive","reason":"setup or agent failure"}'; }
trap failure ERR
systemctl stop ssh.socket ssh.service || true
mkdir /var/lib/math-trial
cd /var/lib/math-trial
"""
    files = dict(AGENT_FILES)
    entry = "cloud_agents.py"
    if reviewers:
        entry = "vm_reviewers.py"
        files[entry] = REVIEWER_WORK
    for name, path in files.items():
        script += f"cat > {name} <<'END_OF_MATH_TRIAL'\n{_program(path)}\nEND_OF_MATH_TRIAL\n"
    return script + f"""chown -R nobody:nogroup /var/lib/math-trial
timeout -k 10s 26m runuser -u nobody -- env HOME=/var/lib/math-trial bash -ec '
timeout -k 5s 10m /usr/bin/python3 -I install_reviewer.py
exec /usr/bin/python3 -I -u {entry}'
"""


def _input_ids(plan):
    """Stable identities of the fixed inputs, independent of leases and tool choices."""
    if plan.get("office"):
        return set()  # The director's inbox has a separate queue and lease.
    # Recover the identities of historical plans without modifying their digests.
    shards = range(plan.get("sessions", 10))
    if plan.get("overlap"):
        return {f"overlap:{12+i//4}:{2+i%4}" for i in shards}
    if plan.get("diverse"):
        return {f"diverse:{i%5}:{i}" for i in shards}
    # New generators should freeze problem_ids in their configuration.
    if "problem_ids" in plan:
        ids = plan["problem_ids"]
        if (not isinstance(ids, list) or len(ids) != plan.get("sessions", 1)
                or not ids or not all(isinstance(i, str) and i and i.strip() == i for i in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("invalid experiment inputs")
        return set(ids)
    if not plan.get("agents"):
        return {"width7:two-edges:24,26,28" if plan.get("branch") else "width7:16,18,20,22"}
    # The original ten sessions and the subsequent holdout set had no topic flag.
    if plan.get("stress"):
        family = "stress"
    elif plan.get("holdout") or plan.get("fresh") or "def _holdout(" in plan["script"]:
        family = "holdout"
    else:
        family = "original"
    return {f"sat:{family}:{i}" for i in shards}


def _check_new_inputs(root, plan):
    """Caller holds the same lock as approval. A failed launch is never replayed."""
    requested = _input_ids(plan)
    for path in root.glob("*/job.json"):
        key = path.parent.name
        if not re.fullmatch("[0-9a-f]{64}", key):
            continue
        job = read(path)
        if job.get("key") != key:
            raise ValueError("mismatched job")
        if job.get("decision") == "approved":
            _, previous = _load(root, key)
            # Relabeling the same self-contained program cannot change its inputs.
            unchanged = (previous["script_sha256"] == plan["script_sha256"]
                         and previous.get("helper") == plan.get("helper"))
            if unchanged or requested & _input_ids(previous):
                raise ValueError(f"experiment inputs already approved in {key[:12]}")


def prepare(root=ROOT, *, branch=False, agents=False, reviewers=False):
    """Freeze one plan. Live proposals eligible for delegated approval can launch immediately."""
    if sum((branch, agents, reviewers)) > 1:
        raise ValueError("select one workload")
    cli = shutil.which("gcloud") or str(Path.home() / "google-cloud-sdk/bin/gcloud")
    project = _command(cli, "config", "get-value", "project")
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
        raise ValueError("no active project")
    config = _reviewer_config() if reviewers else AGENT_CONFIG if agents else BRANCH_CONFIG if branch else CONFIG
    agents = agents or reviewers
    script = _agent_script(reviewers=reviewers) if agents else _program(BRANCH_WORK if branch else WORK)
    helper = _program(WORK) if branch else None
    startup = script if agents else _startup(script, helper)
    if len(startup.encode()) > 240000:
        raise ValueError("oversized workload")
    plan = dict(
        config,
        branch=branch,
        helper=helper,
        project=project,
        cli=str(Path(cli).resolve()),
        name="math-trial-" + secrets.token_hex(12),
        expires=int(time.time()) + 7 * 86400,
        script=script,
        script_sha256=digest(script.encode()),
        controller=digest(Path(__file__).read_bytes()),
    )
    key = digest(encode(plan))
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with _lock(root):
        previous = view(root)
        if previous and previous["state"] in ("pending", "starting", "running"):
            raise ValueError("active request exists")
        _check_new_inputs(root, plan)
        folder = root / key
        folder.mkdir(mode=0o700)
        save(folder / "plan.json", plan)
        save(root / "current.json", key)
    if root.resolve() == ROOT.resolve():
        budget_policy.approve_pending(sys.modules[__name__], cloud=True)
    return key


def _load(root, key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError("invalid cloud key")
    folder = root / key
    plan = read(folder / "plan.json")
    if key != digest(encode(plan)):
        raise ValueError("plan was modified")
    return folder, plan


def source(key, root=ROOT):
    plan = _load(root, key)[1]
    if plan.get("branch"):
        return _startup(plan["script"], plan["helper"])
    return plan["script"]


def _valid(plan):
    branch = plan.get("branch", False)
    if plan.get("agents"):
        reviewers = plan.get("reviewers") is True
        if reviewers and not REVIEWER_WORK.is_file():
            return False
        expected = _reviewer_config() if reviewers else AGENT_CONFIG
        return (
            not branch and plan["helper"] is None
            and digest(Path(__file__).read_bytes()) == plan["controller"]
            and all(plan.get(k) == v for k, v in expected.items())
            and all(path.is_file() for path in AGENT_FILES.values())
            and plan["script"] == _agent_script(reviewers=reviewers)
            and digest(plan["script"].encode()) == plan["script_sha256"]
        )
    main = BRANCH_WORK if branch else WORK
    expected = BRANCH_CONFIG if branch else CONFIG
    return (
        digest(Path(__file__).read_bytes()) == plan["controller"]
        and main.is_file()
        and digest(main.read_bytes()) == plan["script_sha256"]
        and (not branch or (WORK.is_file() and WORK.read_text() == plan["helper"]))
        and all(plan[k] == v for k, v in expected.items())
    )


def view(root=ROOT):
    if not (root / "current.json").exists():
        return None
    key = read(root / "current.json")
    folder, plan = _load(root, key)
    job = {}
    if (folder / "job.json").exists():
        job = read(folder / "job.json")
        if job["key"] != key:
            raise ValueError("mismatched job")
    state = job.get("state", "pending")
    if state in ("pending", "starting"):
        if plan["expires"] <= time.time():
            state = "expired"
        elif not _valid(plan):
            state = "stale"
    details = {
        k: plan[k] for k in (*CONFIG, "project", "name", "expires", "script_sha256")
    }
    return dict(
        details,
        agents=plan.get("agents", False),
        reviewers=plan.get("reviewers", False),
        sessions=plan.get("sessions", 10),
        summary=plan.get("summary"),
        budget_usd=plan.get("budget_usd"),
        key=key,
        state=state,
        status=job.get("status"),
        cleanup=job.get("cleanup"),
    )


def _launch(folder, job):
    try:
        subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).resolve()), "run", job["key"]],
            cwd=BASE,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        save(folder / "job.json", dict(job, state="failed"))
        raise


def action(key, choice, root=ROOT, *, automatic=False):
    with _lock(root):
        current = view(root)
        if (
            not current
            or current["key"] != key
            or current["state"] != "pending"
            or choice not in ("approved", "declined")
        ):
            raise ValueError("not a pending request")
        folder, _ = _load(root, key)
        job = {
            "key": key,
            "decision": choice,
            "time": time.time(),
            "state": "starting" if choice == "approved" else "declined",
        }
        if automatic:
            if choice != "approved":
                raise ValueError("invalid automatic action")
            job.update(budget_policy.receipt(current, cloud=True))
        if choice == "approved":
            shift.claim(folder, math.ceil((current.get("budget_usd") or 0) * 1e9))
        save(folder / "job.json", job)
        if choice == "approved":
            _launch(folder, job)
        return view(root)


def recover_start(root=ROOT):
    if not (root / "current.json").exists():
        return
    with _lock(root):
        current = view(root)
        if current["state"] in ("starting", "running"):
            folder, _ = _load(root, current["key"])
            job = read(folder / "job.json")
            if job["decision"] == "approved":
                _launch(folder, job)


def _instance(plan, command, *args, timeout=30):
    return _command(
        plan["cli"],
        "compute",
        "instances",
        command,
        plan["name"],
        "--project=" + plan["project"],
        "--zone=" + plan["zone"],
        "--quiet",
        *args,
        timeout=timeout,
    )


def _create(folder, plan):
    shift.check(folder, math.ceil((plan.get("budget_usd") or 0) * 1e9))
    startup = folder / "startup.sh"
    if plan.get("agents"):
        startup.write_text(plan["script"])
        options = ["--image-family=ubuntu-2404-lts-amd64", "--image-project=ubuntu-os-cloud",
                   "--tags=research-lab-vm-private-ssh"]
        if plan.get("queue_node"):
            options.append("--no-address")
    else:
        startup.write_text(_startup(plan["script"], plan.get("helper")))
        options = ["--image-family=debian-12", "--image-project=debian-cloud", "--no-address"]
    response = parse(
        _instance(
            plan,
            "create",
            "--machine-type=" + plan["machine"],
            "--provisioning-model=STANDARD",
            *options,
            "--boot-disk-type=pd-standard",
            "--boot-disk-size=10GB",
            "--boot-disk-auto-delete",
            "--no-service-account",
            "--no-scopes",
            "--no-restart-on-failure",
            "--metadata=block-project-ssh-keys=TRUE",
            "--metadata-from-file=startup-script=" + str(startup),
            f"--max-run-duration={plan['minutes']}m",
            "--instance-termination-action=DELETE",
            "--format=json(name,id)",
            timeout=240,
        )
    )
    if isinstance(response, list):
        (response,) = response
    ident = str(response["id"])
    if response["name"] != plan["name"] or not re.fullmatch("[0-9]+", ident):
        raise ValueError("no matching instance")
    return ident


def _sessions(folder, log, started, *, max_calls=6):
    from tools.vm_registry import validate
    for line in reversed(log.splitlines()):
        if line.startswith("LAB_SESSIONS=") and len(line) <= 2048:
            try:
                data = parse(line.removeprefix("LAB_SESSIONS="))
            except ValueError:
                continue
            if validate(data, started, time.time(), limit=AGENT_CONFIG["sessions"], max_calls=max_calls):
                save(folder / "sessions.json", data)
                return


def _collect(plan, job, folder):
    until = job["started"] + plan["minutes"] * 60
    while time.time() < until:
        try:
            log = _instance(plan, "get-serial-port-output", "--port=1")
            if plan.get("agents"):
                _sessions(folder, log, job["started"], max_calls=2 if plan.get("reviewers") else 6)
            if plan.get("reviewers"):
                from tools.vm_reviewers import valid_review
                for line in log.splitlines():
                    if line.startswith("LAB_REVIEW=") and len(line) <= 4096:
                        try:
                            row = parse(line.removeprefix("LAB_REVIEW="))
                        except ValueError:
                            continue
                        if isinstance(row, dict) and valid_review(row.get("index"), row):
                            target = folder / f"review-{row['index']:02}.json"
                            if not target.exists():
                                save(target, row)
            for line in reversed(log.splitlines()):
                if line.startswith("LAB_RESULT=") and len(line) < 65536:
                    result = parse(line.removeprefix("LAB_RESULT="))
                    if isinstance(result, dict) and result.get("status") in (
                        "found",
                        "inconclusive",
                    ):
                        return result
        except (subprocess.SubprocessError, ValueError):
            pass  # Serial output can be temporary or incomplete during boot.
        time.sleep(5 if plan.get("agents") else 12)
    raise TimeoutError("no result")


def _cleanup(plan, job):
    # No blind delete if creation failed, timed out or the name was recycled.
    if not job.get("instance_id"):
        return
    try:
        if _instance(plan, "describe", "--format=value(id)") == job["instance_id"]:
            _instance(plan, "delete", timeout=120)
            job["cleanup"] = "deleted"
    except (OSError, subprocess.SubprocessError):
        pass  # GCE also enforces the maximum runtime and automatic disk deletion.


def execute(key, root=ROOT):
    folder, plan = _load(root, key)
    with (folder / "worker.lock").open("a") as worker:
        fcntl.flock(worker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = folder / "job.json"
        with _lock(root):
            job = read(path)
            if (
                read(root / "current.json") != key
                or job["key"] != key
                or job["decision"] != "approved"
                or job["state"] not in ("starting", "running")
            ):
                raise PermissionError("no matching approval")
            create = job["state"] == "starting"
            if create:
                if not _valid(plan) or time.time() >= plan["expires"]:
                    save(path, dict(job, state="stale"))
                    raise PermissionError("stale authorization")
                # Durable claim before the only create call. Never retry ambiguous launches.
                job.update(state="running", started=time.time(), cleanup="automatic")
                save(path, job)
        state = "failed"
        try:
            try:
                if create:
                    job["instance_id"] = _create(folder, plan)
                    save(path, job)
                if not job.get("instance_id"):
                    raise ValueError("unknown launch outcome")
                # The lease belongs to its original receipt, independent of office holders.
                # Resume verification after a monitor restart during VM teardown.
                result_path = folder / "result.json"
                if job.get("received") is not None:
                    result = read(result_path)
                else:
                    result = _collect(plan, job, folder)
                    job["received"] = time.time()
                    save(result_path, result)
                    save(path, job)
            finally:
                _cleanup(plan, job)
            job["status"] = result["status"]
            if job["status"] == "inconclusive":
                state = "inconclusive"
            elif _valid(plan):
                if plan.get("reviewers"):
                    from tools.vm_reviewers import verify
                elif plan.get("agents"):
                    from tools.cloud_agents import verify
                elif plan.get("branch"):
                    from tools.cloud_branch_work import verify
                else:
                    from tools.cloud_work import verify

                if verify(result) is True:
                    state = "finished"
        finally:
            save(path, dict(job, state=state, ended=time.time()))


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["prepare"]:
        print(prepare())
    elif sys.argv[1:] == ["prepare-agents"]:
        print(prepare(agents=True))
    elif sys.argv[1:] == ["prepare-reviewers"]:
        print(prepare(reviewers=True))
    elif sys.argv[1:] == ["prepare-branch"]:
        print(prepare(branch=True))
    elif len(sys.argv) == 3 and sys.argv[1] == "run":
        execute(sys.argv[2])
    else:
        raise SystemExit("usage: python3 cloud_trial.py prepare | prepare-branch | prepare-agents | prepare-reviewers")
