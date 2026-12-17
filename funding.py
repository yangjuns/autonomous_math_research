"""Approve and start one frozen experiment under a single-use budget."""

import budget_policy
import fcntl
import os
import secrets
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

import parallel_research as batch
from lab import shift
from tools import diagonal_review, reindex_review, sat_repair_trial
from lab.providers import Provider, parse
from lab.store import Store, digest, encode
from tools import independent_trials, branch_checks, branch_policy, scale_trials, three_sat, projection_error, affine_error_review, parallel_witnesses

BASE = Path(__file__).resolve().parent
ROOT = BASE / ".lab" / "funding"
# One new proposal only. Previously approved trials retain their original
# signed scope, cap and single-use decision in their own directory.
CAP = 18_880_000_000
FILES = ("BRANCH_TRIAL.md",)
POLICY_FILE = "BRANCH_POLICY.md"
SCALE_CAP = 471_860_000_000
# Only reviewed, self-contained briefs. Never dispatch the inbox, a chat or an arbitrary path.
CLOUD_TOPICS = {m.TOPIC: m for m in (projection_error, affine_error_review, parallel_witnesses,
                                     sat_repair_trial, diagonal_review, reindex_review)}
PROPOSAL_FILES = (
    "SCALE_TRIAL.md", *FILES, POLICY_FILE, "DIRECT_TRACKS.md", "WIDTH_CONSISTENCY.md",
    *(module.FILE for module in CLOUD_TOPICS.values()),
)
QUESTIONS = (
    "3-SAT。构造极小无解公式，编号 1 到 9 的每个变量正负都出现。"
    "8 到 24 条互异子句，每句恰含三个不同变量，不许有仅一个符号不同的子句对。"
    "尝试少于 24 条。提交带符号整数三元组列表。",
    "图三染色。构造 15 点无三角形的临界图，至多 28 条边，尝试少于 28 条。提交边列表。",
    "团问题。构造两张 n 点 6 正则图，7 ≤ n ≤ 12，尝试 n < 12。"
    "分别在相邻、非相邻点对上统计共同邻居数，两图这两组直方图都要相同。"
    "长度 1 至 n 的闭游走总数也须逐项相同，但仅一张图含四点完全子图。提交 [n,边列表一,边列表二]。",
    "子集和。提交 10 个互异的 1 至 250 的整数，整体最大公因数为 1，总和为偶数 2T。"
    "子集和能取 T−1 和 T+1，不能取 T。对每个模数 2 到 128，均有子集和与 T 同余，"
    "不同模数可用不同子集。尝试通过全部模数直至 256。提交一维整数列表。",
)


def read(path):
    return parse(path.read_bytes())


def save(path, obj):
    temp = path.with_name("." + secrets.token_hex(12))
    try:
        with temp.open("xb") as out:
            out.write(encode(obj))
            out.flush()
            os.fsync(out.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def identity(*, policy=False, topic=None):
    files = (__file__, independent_trials.__file__, branch_checks.__file__, scale_trials.__file__, three_sat.__file__)
    if policy:
        files += (branch_policy.__file__, BASE / "docs" / POLICY_FILE)
    if topic:
        module = CLOUD_TOPICS[topic]
        files += (module.__file__, BASE / "docs" / module.FILE)
    return [*batch.identity(), *(digest(Path(f).read_bytes()) for f in files)]


def scope(scale, policy, independent=False, topic=None):
    if topic is not None:
        if scale or policy or independent or topic not in CLOUD_TOPICS:
            raise ValueError("select one registered topic")
        module = CLOUD_TOPICS[topic]
        return module.TITLE, module.QUESTIONS, (module.FILE,), module.CAP, module
    if independent:
        if policy or scale:
            raise ValueError("select one experiment")
        return "匹配、三染色、图团和整数平分 · 四项独立构造", independent_trials.QUESTIONS, FILES, CAP, independent_trials
    if scale and policy:
        raise ValueError("select one experiment")
    if policy:
        title = "3-SAT 分支规则 · 四路并行"
        return title, branch_policy.QUESTIONS, (POLICY_FILE,), CAP, branch_policy
    if scale:
        title = "100 项独立研究 · 6 个方向 · 最多 100 路并行"
        return title, scale_trials.QUESTIONS, ("SCALE_TRIAL.md",), SCALE_CAP, scale_trials
    title = "3-SAT、图三染色、团问题与子集和 · 四路并行"
    return title, QUESTIONS, FILES, CAP, branch_checks


def prepare(root=ROOT, *, scale=False, policy=False, independent=False, topic=None):
    """Publish one scope. Live proposals eligible for delegated approval can start paid calls."""
    title, questions, files, cap, checker = scope(scale, policy, independent, topic)
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    config = read(BASE / "reviewer.gemini.json")
    config.update(timeout=240 if topic == parallel_witnesses.TOPIC else 600, max_tokens=32768 if topic else 16384)
    provider = Provider(**config)
    if provider.provider != "gemini" or provider.bound * len(questions) > cap:
        raise ValueError("review provider and reservation")
    plan = {
        "title": title,
        "scale": scale,
        "questions": list(questions),
        "cap": cap,
        # 500–2,000 input and 3,400–16,384 output tokens per call.
        "estimate": [7_000_000_000, 33_570_000_000] if scale else [280_000_000, 1_350_000_000],
        "workers": len(questions),
        "expected_points": None,
        "files": {name: (BASE / "docs" / name).read_text() for name in files},
        "provider": config,
        "destination": provider.destination,
        "controller": identity(policy=policy, topic=topic),
        "expires": int(time.time()) + 7 * 86400,
    }
    if topic:
        plan.update(topic=topic, goal=checker.GOAL,
                    estimate=[70_000_000 * len(questions), 663_360_000 * len(questions)])
    if independent:
        plan["independent"] = True
    if policy:
        plan["policy"] = True
        baseline = sum(branch_policy.BASELINE)
        target = baseline * 95 // 100
        plan["goal"] = (
            "本机测试集已用于调整对照规则，外部模型看不到测试样例。目标是 38 道题全部判定正确，"
            f"总分支数从本机最优对照的 {baseline} 次降至最多 {target} 次，"
            f"至少减少 {baseline - target} 次（达到 5% 的目标），"
            "各组分支数增加不超过 10%。四条规则各征集一次，未达标不续跑。"
            "有限测试不能推出一般的多项式时间算法。"
        )
    key = digest(encode(plan))
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (root / "current.json").exists() and view(root)["state"] not in (
            "declined",
            "expired",
            "finished",
            "partial",
            "stale",
            "failed",
        ):
            raise ValueError("an active request already exists")
        # Check before reserving money. Neither a new expiry nor a new title
        # makes the same mathematical question a new experiment.
        for path in root.glob("*/decision.json"):
            if read(path)["state"] != "approved":
                continue
            prior = load(root, path.parent.name)[1]
            if ((topic and prior.get("topic") == topic)
                    or set(questions).intersection(prior["questions"])):
                raise ValueError("previously approved research input")
        folder = root / key
        folder.mkdir(mode=0o700)
        save(folder / "plan.json", plan)
        save(root / "current.json", key)
    if root.resolve() == ROOT.resolve():
        budget_policy.approve_pending(sys.modules[__name__], cloud=False)
    return key


def load(root, key):
    if (
        not isinstance(key, str)
        or len(key) != 64
        or any(c not in "0123456789abcdef" for c in key)
    ):
        raise ValueError("invalid plan")
    folder = root / key
    plan = read(folder / "plan.json")
    if digest(encode(plan)) != key:
        raise ValueError("modified plan")
    return folder, plan


def view(root=ROOT):
    if not (root / "current.json").exists():
        return None
    key = read(root / "current.json")
    folder, plan = load(root, key)
    state = "pending"
    decided = None
    if (folder / "decision.json").exists():
        receipt = read(folder / "decision.json")
        if receipt["key"] != key:
            raise ValueError("mismatched receipt")
        state = receipt["state"]
        decided = receipt["time"]
    if (folder / "job.json").exists():
        state = read(folder / "job.json")["state"]
    elif state in ("approved", "pending"):
        if time.time() >= plan["expires"]:
            state = "expired"
        elif plan["controller"] != identity(policy=plan.get("policy", False), topic=plan.get("topic")):
            state = "stale"
    public = {
        k: plan[k]
        for k in (
            "title",
            "questions",
            "cap",
            "estimate",
            "expected_points",
            "expires",
            "destination",
        )
    }
    if plan.get("policy") or plan.get("topic"):
        public["goal"] = plan["goal"]
    if state in ("finished", "partial") and (folder / "summary.json").exists():
        summary = read(folder / "summary.json")
        public["completed"] = sum(
            r["state"] == "unverified" for r in summary["answers"]
        )
        if "checks" in summary:
            public["verified"] = sum(check["passed"] for check in summary["checks"])
            if any("improved" in check for check in summary["checks"]):
                public["improved"] = sum(
                    check.get("improved", False) for check in summary["checks"]
                )
        public["spent"] = summary["root_balance"]["spent_nusd"]
        public["held"] = summary["root_balance"]["reserved_nusd"]
    return dict(
        public,
        key=key,
        state=state,
        decided=decided,
        model=plan["provider"]["model"],
        files=list(plan["files"]),
        workers=plan.get("workers", 1),
        max_tokens=plan["provider"]["max_tokens"],
        reservation=Provider(**plan["provider"]).bound,
    )


def action(key, choice, root=ROOT, *, automatic=False):
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = view(root)
        if not current or key != current["key"]:
            raise ValueError("wrong request")
        folder, _ = load(root, key)
        receipt = {"key": key, "time": time.time()}
        if choice not in ("approved", "declined") or current["state"] != "pending":
            raise ValueError("decision conflict")
        decision = dict(
            receipt, state=choice, cap=current["cap"], auto_start=choice == "approved"
        )
        if automatic:
            if choice != "approved":
                raise ValueError("invalid automatic action")
            decision.update(budget_policy.receipt(current, cloud=False))
        if choice == "approved":
            shift.claim(folder, current["cap"])
        save(folder / "decision.json", decision)
        if choice == "approved":
            _launch(folder, decision)
        return view(root)


def _launch(folder, decision):
    # Caller holds the funding lock. The worker must claim "starting" under
    # the same lock before any provider request can leave the machine.
    key = decision["key"]
    job = {"key": key, "time": decision["time"], "state": "starting"}
    try:
        save(folder / "job.json", job)
        subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).resolve()), "run", key],
            cwd=BASE,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        save(folder / "job.json", dict(job, state="failed"))
        raise


def recover_start(root=ROOT):
    """Resume only an explicit combined decision that no worker has claimed."""
    if not (root / "current.json").exists():
        return
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = view(root)
        if current["state"] not in ("approved", "starting"):
            return
        folder, plan = load(root, current["key"])
        decision = read(folder / "decision.json")
        if decision.get("auto_start") is not True or decision["state"] != "approved":
            return
        if (
            time.time() >= plan["expires"]
            or identity(policy=plan.get("policy", False), topic=plan.get("topic")) != plan["controller"]
        ):
            save(folder / "job.json", {"key": current["key"], "state": "stale"})
            return
        shift.check(folder, plan["cap"])
        _launch(folder, decision)


def execute(key, root=ROOT):
    folder, plan = load(root, key)
    policy = plan.get("policy") is True
    topic = plan.get("topic")
    _, questions, files, cap, checker = scope(plan.get("scale") is True, policy, plan.get("independent") is True, topic)
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        receipt = read(folder / "decision.json")
        job = read(folder / "job.json")
        if (
            receipt["state"] != "approved"
            or receipt.get("auto_start") is not True
            or receipt["key"] != key
            or job["key"] != key
            or receipt["cap"] != plan["cap"]
            or plan["cap"] != cap
            or plan["workers"] != len(plan["questions"])
            or plan["questions"] != list(questions)
            or set(plan["files"]) != set(files)
            or job["state"] != "starting"
            or read(root / "current.json") != key
        ):
            raise PermissionError("no matching authorization")
        shift.check(folder, cap)
        save(folder / "job.json", dict(job, state="running"))
    status = "failed"
    try:
        if time.time() >= plan["expires"] or identity(policy=policy, topic=topic) != plan["controller"]:
            raise PermissionError("approval expired or controller changed")
        provider = Provider(**plan["provider"])
        if provider.destination != plan["destination"] or provider.provider != "gemini":
            raise PermissionError("unexpected provider")
        work = folder / "trial"
        work.mkdir(mode=0o700)
        store = Store(work)
        with closing(store.db):
            try:
                save(
                    work / "budget.json",
                    dict.fromkeys(["daily_nusd", "per_job_nusd", "total_nusd"], cap),
                )
                notes = "\n\n".join(plan["files"].values())
                frozen = batch.freeze(
                    store, notes, plan["questions"], provider, workers=plan["workers"]
                )
                save(
                    folder / "dispatch.json",
                    {
                        batch.operation_id(job): i
                        for i, job in enumerate(store.read(frozen)["plans"])
                    },
                )
                summary = batch.run(
                    store, frozen, BASE.parent / "research_lab/data/settings.json"
                )
                summary["checks"] = [
                    checker.review(i, store.read(row["result"]))
                    if row["state"] == "unverified"
                    else {"passed": False, "reason": "no complete answer"}
                    for i, row in enumerate(summary["answers"])
                ]
                save(folder / "summary.json", summary)
                status = (
                    "finished"
                    if all(r["state"] == "unverified" for r in summary["answers"])
                    else "partial"
                )
            finally:
                store.pause(True)
                save(work / "budget.json", {})
    finally:
        save(folder / "job.json", dict(job, state=status, ended=time.time()))


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 3 and sys.argv[1] == "prepare-topic":
        print(prepare(topic=sys.argv[2]))
    elif sys.argv[1:] == ["prepare-independent"]:
        print(prepare(independent=True))
    elif sys.argv[1:] == ["prepare-scale"]:
        print(prepare(scale=True))
    elif sys.argv[1:] == ["prepare-policy"]:
        print(prepare(policy=True))
    elif sys.argv[1:] == ["prepare"]:
        print(prepare())
    elif len(sys.argv) == 3 and sys.argv[1] == "run":
        execute(sys.argv[2])
    else:
        raise SystemExit("usage: python3 funding.py prepare | prepare-scale | prepare-policy | prepare-independent | prepare-topic TOPIC")
