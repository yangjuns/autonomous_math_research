"""Preview one already prepared hypothesis window and submit only its exact digest.

    python3 -B -m tools.hypothesis_dispatch
    python3 -B -m tools.hypothesis_dispatch --dispatch PREVIEW_SHA256

Both commands check the pending selection against the current signed order.
Only hypothesis_handoff can register it, obtain an approval and enter the pool.
"""
import argparse
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import budget_policy
from lab import mission, shift
from lab.providers import parse
from lab.store import digest, encode
from tools import hypothesis_handoff as handoff, hypothesis_plan, hypothesis_status
from tools import separation as grant, separation_status as status, study_close, study_intake


class Refused(ValueError):
    """Only fixed diagnostics reach the CLI."""


def _require(ok, message):
    if not ok:
        raise Refused(message)


def _prior():
    pointer = shift.LAB / grant.POINTER
    _require(grant.agenda.CURRENT.pointer == grant.POINTER
             and tuple(grant.agenda.registered()) == grant.agenda.REGISTERED
             and status._pointer() == pointer, "当前签批与登记顺序不符")
    key = status._read(pointer)
    _require(re.fullmatch("[a-f0-9]{64}", key), "前一签批摘要无效")
    return pointer, key


def _check_pool(pointer, parallel):
    # Match handoff's shared-pool admission, including its checks of live
    # leases. Never require all earlier reviews to finish before submission.
    previous = study_close.POOL_ADMISSION
    try:
        study_close.POOL_ADMISSION = parallel
        study_close.checked_prior(pointer, time.time())
        grant._check_prior(shift.LAB / "funding")
    finally:
        study_close.POOL_ADMISSION = previous


def preview(name=None):
    """Return only public counts, ordered lane IDs and immutable handoff inputs."""
    raw = hypothesis_status._bytes(handoff.NEXT)
    pending, _, _ = hypothesis_status._metadata(raw)
    _require(name is None or name == pending, "指定窗口与已选窗口不同")
    _require(pending != grant.agenda.CURRENT.name, "当前窗口已登记，没有新的待派窗口")
    pointer, prior = _prior()
    proof = hypothesis_status._bytes(mission.PROOF)
    review = digest(proof)
    # check_inputs replays the ranked .pool selection, checks the frozen
    # .window, active policy, proof digest, depth and stop flags.
    plan, batch = handoff.check_inputs(SimpleNamespace(name=pending, review=review))
    _require(encode(plan) == raw, "待派窗口在核对期间发生变化")
    descriptor = batch / (pending + ".json")
    description = hypothesis_status._bytes(descriptor)
    spec = parse(description)
    lanes = [entry["id"] for entry in plan["items"]]
    _require(spec["name"] == pending and list(spec["files"]) == lanes
             and all(spec["files"][lane] == f"{pending}-{lane}.json" for lane in lanes),
             "合批文件与已选题序不一致")
    item = study_intake.prepare(**spec)
    handoff.verify_order(plan, item)
    check = item["preflight"]
    cap = check["cap_nusd"]
    _require(check["ok"] is True and check["preflight_only"] is True
             and check["questions"] == len(item["lanes"])
             and check["max_calls"] == check["questions"] + len(lanes)
             and check["peak_draft_bytes"] + 3900 <= check["input_limit_bytes"]
             and check["model"] == "gpt-6.3-astra" and check["reasoning_effort"] == "max",
             "题目、调用上限、模型或输入预检不符")
    _require(cap == item["candidate"]["study"]["cap"]
             and 0 < check["estimate_nusd"] <= check["bound_nusd"] <= cap
             and budget_policy.eligible(dict(state="pending", cap=cap), cloud=False),
             "整单金额不在自动审批范围内")
    record = parse(proof)
    focus = mission.focus(0, record)
    scope = dict(grant.protocol.scope_for(SimpleNamespace(name=pending)), reviewed_at=focus["reviewed_at"])
    _require((not focus["plans"] or focus["remaining"])
             and mission.related(dict(proof_scope=scope, title=spec["title"]), record),
             "当前证明复核不允许此项研究")
    _check_pool(pointer, plan["x"])
    allowance = shift.active()
    _require(allowance and time.time() + grant.RATE.timeout < allowance["end"]
             and not shift._over_limit(allowance, cap), "本班次余额或剩余时间不足")
    _require(_prior() == (pointer, prior) and not grant.study._stopped()
             and hypothesis_status._bytes(handoff.NEXT) == raw
             and hypothesis_status._bytes(mission.PROOF) == proof
             and hypothesis_status._bytes(descriptor) == description
             and hypothesis_status._bytes(batch / (pending + ".window")) == raw
             and digest(hypothesis_status._bytes(batch / (pending + ".pool"))) == plan["pool_sha256"]
             and all(digest(encode(study_intake._read(study_intake._source_path(file)))) == item["sources"][lane]
                     for lane, file in spec["files"].items()),
             "签批、窗口或证明复核已经变更")
    result = dict(name=pending, prior=prior, review=review, intake=digest(encode(item)), cap=cap,
                  unit="math-research-pursuit-" + pending.split("-", 3)[3],
                  window_sha256=digest(raw), pool_sha256=plan["pool_sha256"],
                  selected=lanes, preflight=check, exclusive_limit_usd=budget_policy.LIMIT_USD,
                  shift={k: allowance[k] for k in ("start", "end", "cap_nusd")})
    return dict(result, preview_sha256=digest(encode(result)))


def dispatch(expected, *, name=None):
    _require(not (shift.LAB / "research-pools" / "primary.json").exists(),
             "自主三池已接管，旧入口仅供核对")
    """Submit once. Activation still requires the handoff service's own checks."""
    _require(type(expected) is str and re.fullmatch("[a-f0-9]{64}", expected), "预览摘要格式错误")
    current = preview(name)
    _require(current["preview_sha256"] == expected, "预览摘要不匹配，请重新核对窗口与金额")
    command = ["systemd-run", "--user", "--unit=" + current["unit"],
               "--working-directory=" + str(hypothesis_plan.ROOT), "--property=RuntimeMaxSec=14400",
               "--property=UMask=0077", "--property=LimitCORE=0", "--property=NoNewPrivileges=yes",
               "--collect", "/usr/bin/python3", "-B", "-u", "-m", "tools.hypothesis_handoff"]
    for key in ("prior", "name", "review", "intake", "cap"):
        command.extend(("--" + key, str(current[key])))
    subprocess.run(command, check=True, timeout=25, capture_output=True)
    return dict(state="submitted", name=current["name"], unit=current["unit"], preview_sha256=expected)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读核对已准备的窗口。明确指定预览摘要后提交一次。",
                                     allow_abbrev=False)
    parser.add_argument("--name", help="可选的窗口名校验，不改变当前选择")
    parser.add_argument("--dispatch", metavar="PREVIEW_SHA256", help="提交本次核对的完整工单")
    args = parser.parse_args(argv)
    try:
        result = preview(args.name) if args.dispatch is None else dispatch(args.dispatch, name=args.name)
    except Refused as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except subprocess.SubprocessError:
        print("无法确认交接服务状态。请先核对服务与登记记录，不自动重发。", file=sys.stderr)
        return 1
    except hypothesis_status.ERRORS:
        print("无法核实候选、排名、当前签批或席位，交接未确认。", file=sys.stderr)
        return 1
    print(encode(result).decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
