"""Local research dashboard, dispatch control and scoped budget approvals."""

import argparse
import json
import re
import secrets
import sqlite3
import stat
import time
from concurrent.futures import Future
from contextlib import closing
from threading import Lock
from datetime import date, datetime
from html import escape
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import budget_policy
import research_updates
import institute_costs
import cloud_trial
import funding
from prior_work import catalog

TOKEN = secrets.token_urlsafe(32)
POOL_TOKEN = secrets.token_urlsafe(32)
_dispatch_lock = Lock()

BASE = Path(__file__).resolve().parent
ROOT = BASE / ".lab/night"
STAGES = ("pilot", "initial", "extended", "ablation", "long")
PAGES = {
    "/graph": "graph.html",
    "/calls": "calls.html",
    "/architecture": "architecture.html",
    "/": "index.html", "/research": "research.html", "/atlas": "atlas.html",
    "/results": "results.html",
}
TRANSLATIONS = {
    "/": "home", "/research": "research", "/results": "results",
    "/architecture": "workflow", "/calls": "workflow",
    "/graph": "library", "/atlas": "library",
}
ASSETS = {
    **{f"/i18n-{name}.js": "text/javascript" for name in TRANSLATIONS.values()},
    "/language.js": "text/javascript",
    "/graph.css": "text/css",
    "/graph-layout.js": "text/javascript",
    "/graph.js": "text/javascript",
    "/calls.js": "text/javascript",
    "/calls.css": "text/css",
    "/architecture.js": "text/javascript",
    "/architecture.css": "text/css",
    "/navigation.js": "text/javascript",
    "/results.js": "text/javascript",
    "/results.css": "text/css",
    "/proof.js": "text/javascript",
    "/sync.js": "text/javascript",
    "/app.js": "text/javascript",
    "/style.css": "text/css",
    "/road.css": "text/css",
    "/road.js": "text/javascript",
    "/funding.js": "text/javascript",
    "/funding.css": "text/css",
    "/atlas.css": "text/css",
    "/atlas.js": "text/javascript",
    "/arxiv.json": "application/json",
}
NOTES = {
    "proof-front": "PROOF_DIAGONAL.md",
    "unary-diagonal": "DIAGONAL_AUDIT.md",
    "tensor-support": "SPARSE_ALGEBRA.md",
    "boundary-rank": "BOUNDARY_RANK.md",
    "marginals": "MARGINAL_RELAXATION.md",
    "archived-cuts": "CLOUD_RECHECK.md",
    "clique-walk": "CLIQUE_WALK_TRIAL.md",
    "linear-matching": "LINEAR_MATCHING_TRIAL.md",
    "cycle-cut": "CYCLE_CUT_TRIAL.md",
    "subset-moduli": "SUBSET_MODULI_TRIAL.md",
    "tail-cost": "TAIL_COST.md",
    "growth-samples": "GROWTH_SAMPLES.md",
    "strategy-proposal": "STRATEGY_PROPOSAL.md",
    "matching-followup": "MATCHING_FOLLOWUP.md",
    "parity-followup": "PARITY_FOLLOWUP.md",
    "new-directions": "NEW_DIRECTIONS.md",
    "proposal-lower": "PROPOSAL_LOWER.md",
    "resolution-limit": "RESOLUTION_LIMIT.md",
    "branches": "BRANCH_EXPERIMENTS.md",
    "branch-replay": "DIRECTOR_REPORT.md",
    "reuse-limit": "SAT_REUSE_LIMIT.md",
    "parameter-check": "WIDTH_PARAMETER_CHECK.md",
    "open-directions": "OPEN_DIRECTIONS.md",
    "width": "WIDTH_FIVE.md",
    "depth": "DEPTH_FOUR.md",
    "depth6": "DEPTH_SIX.md",
    "depth7": "DEPTH_SEVEN.md",
    "packing2": "WIDTH_PACKING2.md",
    "consistency": "WIDTH_CONSISTENCY.md",
    "direct": "DIRECT_TRACKS.md",
    "frequency": "FREQUENCY_OBSTRUCTION.md",
    "rounding2": "WIDTH_ROUNDING2.md",
    "upper": "WIDTH_UPPER.md",
    "rounding": "WIDTH_ROUNDING.md",
    "packing": "WIDTH_PACKING.md",
    "guard": "GUARD_COVER.md",
    "guard-exact": "GUARD_EXACT.md",
    "flowers": "FLOWER_SEARCH.md",
    "tensor": "TENSOR_BRIDGE.md",
    "rounding3": "WIDTH_ROUNDING3.md",
    "reading": "PRIOR_WORK.md",
    "terms": "BACKDOOR_TERMS.md",
    "lower": "WIDTH_LOWER.md",
}


def dashboard_page(path):
    folder = BASE / "dashboard"
    template = (folder / PAGES[path]).read_text()
    navigation = (folder / "navigation.html").read_text()
    display = {}
    if path == "/research":
        directions = read(folder / "directions.json")
        groups = {}
        for key, entry in directions.items():
            buttons = groups.setdefault(entry["group"], [])
            data = escape(json.dumps(entry, ensure_ascii=False))
            active = ' aria-pressed="true"' if key == next(iter(directions)) else ''
            buttons.append(f'<button id="{escape(key)}"{active} data-branch="{data}">'
                           f'{escape(entry["label"])}</button>')
        markup = "".join(f'<div><b>{escape(group)}</b><div>{"".join(buttons)}</div></div>'
                         for group, buttons in groups.items())
        display["branch-count"] = len(directions)
    if path == "/":
        proof = proof_snapshot(read(folder / "proof.json"))
        display = proof["display"].copy()
        display.setdefault("speed-angle", "-90")
        display.update(dict.fromkeys(("spentAll", "heldAll", "approvedCap", "batchSpent"), "—"))
        try:
            status = snapshot()
            costs = status["finances"]
            latest = costs["latest_approved"]
            institute = costs.get("institute")
            if institute:
                display.update(
                    instituteTotal=f"${institute['total'] / 1e9:.2f}",
                    vmCost=f"${institute['vm'] / 1e9:.2f}",
                    backupCost=(f"${institute['backup'] / 1e9:.2f}"
                                if institute["backup"] is not None else "待核对"),
                    usageNote=institute["note"],
                )
            display.update(
                spentAll=f"${costs['spent'] / 1e9:.2f}",
                heldAll=f"${costs['held'] / 1e9:.2f}",
                approvedCap=f"${latest['cap'] / 1e9:.2f}" if latest else "暂无",
                batchSpent=f"${latest['spent'] / 1e9:.2f}" if latest else "—",
            )
        except (OSError, sqlite3.Error, ValueError):
            pass  # Keep the proof visible while waiting for a successful sync.

    # HTML is read on every request, even before a new data provider is
    # running. Render once so values are escaped and never reinterpreted.

    def render_field(match):
        value = display.get(match[1])
        if value is None:
            return "-90" if match[1] == "speed-angle" else "—"
        return escape(str(value))

    template = re.sub(r"\{\{\s*([\w-]+)\s*\}\}", render_field, template)
    if path == "/research":
        template = template.replace("<!-- branch buttons -->", markup)
    link = 'href="/#roadmap"' if path == "/" else f'href="{path}"'
    navigation = navigation.replace("i18n-PAGE.js", f"i18n-{TRANSLATIONS[path]}.js")
    navigation = navigation.replace(link, link + ' aria-current="page"')
    return template.replace("<!-- site navigation -->", navigation).encode()


def read(path):
    return json.loads(path.read_bytes())


def ledger(folder):
    uri = (folder / "lab.db").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=0.3)) as db:
        return db.execute(
            """SELECT coalesce(sum(cost),0),
                      coalesce(sum(bound) FILTER (WHERE cost IS NULL),0),
                      count(*) FROM model_calls"""
        ).fetchone()


def earlier_results(lab):
    """Only expose checked formulas and terms, never model messages."""
    for run in ("phase-e", "phase-e-eight"):
        report = lab / run / "PROGRESS.md"
        if not report.exists():
            continue

        def obj(digest, folder=report.parent):
            if not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError("Bad artifact id")
            return read(folder / "objects" / digest)

        for line in report.read_text().splitlines():
            if (
                "| P3 | formal proof accepted |" not in line
                and "| sat | P1 |" not in line
            ):
                continue
            plan, ref = re.findall(r"objects/([0-9a-f]{64})", line)
            item = obj(ref)
            title = (
                ("首轮" if run == "phase-e" else "第二轮")
                + " · 第 "
                + line[3:5]
                + " 题"
            )
            if "| formal |" in line:
                yield {
                    "title": title,
                    "lean": obj(plan)["objective"]["lean"],
                    "term": obj(item["artifact"])["term"],
                }
            else:
                w = max(
                    (m for m in item["measurements"] if m["h"]),
                    key=lambda m: Fraction(m["b"], m["h"]),
                )
                yield {
                    "title": title,
                    "witness": w["clauses"],
                    "score": str(Fraction(w["b"], w["h"])),
                }


def bounds(note):
    """Read the displayed inequality only. Never infer results from search logs."""
    formula = re.search(
        r"\\frac\{(\d+)\}\{([1-9]\d*)\}\s*\\le\s*\\sup_F\s*\\frac\{b\(F\)\}\{h\(F\)\}\s*\\le\s*(?:\\frac\{(\d+)\}\{([1-9]\d*)\}|(\d+(?:\.\d+)?))(?![\d/])",
        note,
    )
    if formula:
        a, b, c, d, number = formula.groups()
        upper = Fraction(number) if number else Fraction(int(c), int(d))
        return [str(Fraction(int(a), int(b))), str(upper)]
    return None


def research_bounds(folder):
    """Combine explicit written results, ignoring unpublished search output."""

    def note(key):
        path = folder / NOTES[key]
        return path.read_text() if path.is_file() else ""

    original = bounds(note("width"))
    lo, hi = map(Fraction, original) if original else (None, None)
    for key in ("lower", "packing", "packing2", "consistency"):
        lower = re.search(r"\\sup_\{h>0\}\s*b/h\s*\\ge\s*(\d+/[1-9]\d*)", note(key))
        if lower:
            lo = max(lo or 0, Fraction(lower[1]))
    for key in ("upper", "rounding2", "rounding3"):
        upper = re.search(r"b\s*\\le\s*\\frac\{(\d+)\}\{([1-9]\d*)\}\s*h", note(key))
        if upper:
            limit = Fraction(int(upper[1]), int(upper[2]))
            hi = min(hi or limit, limit)
    if lo and hi and lo <= hi:
        return [str(lo), str(hi)]
    return None


PROOF_TARGET = date(2027, 6, 15)
# Freeze the reference so the same measured rate always gives the same reading.
PROOF_REFERENCE = 100 / 182
SPEED_TARGET = 1


def reviewed_points(record):
    """Score only the strongest single argument at the latest evidence cutoff."""
    review = record["reviews"][-1]
    if "proof_plans" not in record:  # Older snapshots stored the reviewed total.
        return review["points"]
    best = 0
    for plan, evidence in review["verified"].items():
        weights = record["proof_plans"][plan]
        if (
            "conclusion" not in weights
            or any(type(w) is not int or w <= 0 for w in weights.values())
            or sum(weights.values()) != 100
        ):
            raise ValueError("invalid proof weights")
        if evidence.keys() - weights.keys() or any(
            not isinstance(ref, str) or not ref.strip() for ref in evidence.values()
        ):
            raise ValueError("missing or unknown proof evidence")
        if "conclusion" in evidence and evidence.keys() != weights.keys():
            raise ValueError("incomplete proof cannot certify the conclusion")
        best = max(best, sum(weights[key] for key in evidence))
    return best


def proof_snapshot(record):
    """Use the same cutoff for proof credit, time and settled API spending."""
    last = record["reviews"][-1]
    points = reviewed_points(record)
    at = datetime.fromisoformat(last["at"])
    days = (at - datetime.fromisoformat(record["started"])).total_seconds() / 86400
    if not 0 <= points <= 100 or days <= 0 or last["spent_nusd"] < 0:
        raise ValueError("invalid proof review")
    spent = last["spent_nusd"] / 1e9
    # At zero, use the reciprocal of the Poisson rate's posterior mean
    # under Jeffreys' prior, (0 + 1/2) / days. Keep this out of proof credit.
    basis = "observed" if points else "model"
    denominator = points if points else 0.5
    unit_days = days / denominator
    unit_cost = spent / denominator
    remaining = 100 - points
    estimates = {
        "points": points,
        "days_per_point": unit_days,
        "usd_per_point": unit_cost,
        "remaining_days": remaining * unit_days,
        "remaining_usd": remaining * unit_cost,
    }
    daily = points / days
    speed = 60 * daily / PROOF_REFERENCE
    # Both labels and the gauge share one reading. Only the physical dial saturates.
    score = f"{speed:,.1f} 分" if speed else "0 分"
    threshold = SPEED_TARGET
    if speed < threshold and round(speed, 1) == threshold:
        score = f"{speed:.3f} 分" if round(speed, 3) < threshold else f"不足 {threshold} 分"
    angle = min(speed, 120) * 1.5 - 90
    speed_note = f"60 分对应每天推进约 {PROOF_REFERENCE:.4f} 个百分点。"
    if not points and "proof_plans" in record:
        if record["proof_plans"]:
            reason = "方案已登记，最近一次复核确认的有效步骤为零。"
        else:
            reason = "尚未登记能推出最终结论的方案。登记时固定各步权重，首个步骤通过复核即可计分。"
        speed_note = reason + speed_note

    window = (PROOF_TARGET - at.date()).days
    required_days = window / remaining if remaining and window > 0 else None
    required_daily = 1 / required_days if required_days else None
    if not remaining:
        target_note = "最终证明已通过复核。"
    elif window <= 0:
        target_note = "已到目标日期，复核进度仍未达到 100%。"
    else:
        gap = required_daily - daily
        comparison = (f"每天还差 {gap:.4g} 个百分点。" if gap > 0
                      else "实测平均速度已达到目标要求。")
        target_note = (
            f"复核时还剩 {window} 天，需每天推进 {required_daily:.4g} 个百分点"
            f"（每 {required_days:.2f} 天 1 个百分点）。{comparison}不保证按期完成。"
        )

    display = {
        "review-date": "复核于 " + at.strftime("%Y-%m-%d %H:%M:%S"),
        "forecast-basis": "按复核实测速度预计" if points else "模型粗估 · 高度不确定",
        "proof-progress": f"{points:g}%",
        "daily-pace": f"实测速率为每天 {daily:.4g} 个百分点",
        "proof-speed": score,
        "speed-value": score,
        "speed-angle": f"{angle:.8g}",
        "proof-speed-note": speed_note,
        "proof-finding": last.get("finding", ""),
        "time-label": "每推进 1 个百分点需要多久",
        "cost-label": "每推进 1 个百分点需要多少钱",
        "proof-days": f"{unit_days:,.2f} 天",
        "proof-cost": f"${unit_cost:,.2f}",
        "elapsed-proof": "实测平均用时" if points else "模型估算用时",
        "observed-cost": "实测平均 API 费用" if points else "模型估算 API 费用",
        "remaining-label": "预计剩余时间" if points else "模型估算剩余时间",
        "remaining-time": f"{estimates['remaining_days']:,.2f} 天",
        "budget-label": "预计剩余 API 费用" if points else "模型估算剩余 API 费用",
        "remaining-cost": f"${estimates['remaining_usd']:,.2f}",
        "pace-note": (
            "按全程复核进度和同期登记费用估算，后续证明难度可能变化。"
            if points else "零进度时，泊松模型用复核期天数和同期费用的两倍估算每个百分点。模型不计入速度分，也不保证能完成证明。"
        ),
        "target-title": f"半年目标 · {PROOF_TARGET.year} 年 {PROOF_TARGET.month} 月 {PROOF_TARGET.day} 日",
        "target-pace": target_note,
    }
    return dict(
        last,
        **estimates,
        estimate_basis=basis,
        hours=days * 24,
        daily_points=daily,
        speed_score=speed,
        forecast=dict(basis=basis, **estimates),
        target=dict(date=PROOF_TARGET.isoformat(), days_per_point=required_days, daily_points=required_daily),
        display=display,
    )


def goal_metrics(goals, spent, start, end, now):
    """One credit per scheduled objective, at its first qualifying grade."""
    total = len(goals)
    hits = [t for t in goals.values() if t is not None and t <= now]
    points = 100 * len(hits) / total if total else None
    seconds = min(now, end) - start if start is not None else 0
    recent = sum(t > now - 86400 for t in hits)
    return {
        "total": total,
        "met": len(hits),
        "percent": points,
        "daily_points": points * 86400 / seconds if total and seconds > 0 else None,
        "recent_points": 100 * recent / total if total else None,
        "usd_per_point": spent / 1e9 / points if points else None,
        "hours": max(0, seconds) / 3600,
        "ended": end if end < now else None,
    }


def finances(lab, spent, held, calls, *, balance=None, now=None):
    balance = balance or ledger
    now = time.time() if now is None else now
    # Explicit live roots only. Archived copies and offline test ledgers overlap.
    groups = [
        {"label": "Step 4 · 含试跑与验证", "spent": spent, "held": held, "calls": calls}
    ]

    def add(label, paths):
        values = {p: balance(p) for p in paths if (p / "lab.db").is_file()}
        if values:
            known, reserved, count = map(sum, zip(*values.values()))
            groups.append(
                {"label": label, "spent": known, "held": reserved, "calls": count}
            )
        return values

    add(
        "早期实验与验证",
        [
            lab / name
            for name in (
                "research-01",
                "semantic-01/review",
                "phase-e",
                "phase-e-eight",
            )
        ],
    )
    add("Astra 独立研究", sorted(lab.glob("astra-*")))
    root = lab / "funding"
    approvals = []
    batches = []
    paths = {"用户网页审批": [], "自动审批": []}
    unassigned = set(root.glob("*/trial"))

    def origin(receipt):
        return "自动审批" if receipt.get("automatic") is True else "用户网页审批"


    for path in root.glob("*/decision.json"):
        receipt = funding.read(path)
        if receipt["state"] != "approved":
            continue
        if receipt["key"] != path.parent.name:
            raise ValueError("mismatched budget receipt")
        folder, plan = funding.load(root, receipt["key"])
        if receipt["cap"] != plan["cap"]:
            raise ValueError("mismatched budget cap")
        trial = folder / "trial"
        paths[origin(receipt)].append(trial)
        unassigned.discard(trial)
        approvals.append((receipt["time"], folder, receipt["cap"]))
        batches.append(dict(kind="API", origin=origin(receipt), by=receipt.get("approved_by"),
                            at=receipt["time"], title=plan["title"], cap=receipt["cap"]))
    trials = {}
    for label, folders in paths.items():
        trials.update(add(label, folders))
    add("未匹配审批记录", unassigned)
    for batch, (_, folder, _) in zip(batches, approvals):
        known, reserved, _ = trials.get(folder / "trial", (0, 0, 0))
        batch.update(spent=known, held=reserved)
    latest = None
    if approvals:
        _, folder, cap = max(approvals)
        known, reserved, _ = trials.get(folder / "trial", (0, 0, 0))
        latest = {"cap": cap, "spent": known, "held": reserved}
    cloud_estimates = []
    instances = set()
    times = institute_costs.instance_times(lab)
    for path in (lab / "cloud-trial").glob("*/job.json"):
        job = read(path)
        if job.get("decision") == "approved":
            if job["key"] != path.parent.name:
                raise ValueError("mismatched cloud receipt")
            _, plan = cloud_trial._load(path.parent.parent, job["key"])
            estimate = None
            accrued = institute_costs.vm_cost(plan, job, times, now)
            if job.get("instance_id"):
                instance = str(job["instance_id"])
                if instance in instances:
                    accrued = None  # retain approval history, only charge once
                instances.add(instance)
                estimate = plan["estimate_usd"]
                cloud_estimates.append(estimate)
            title = ("模计数 Frege · 可替换参数及公理核对" if plan.get("frege_interface") else
                     "模计数 Frege · 依赖闭包与直接编译" if plan.get("frege_replay") else
                     "模计数 Frege · 公开基线独立复编" if plan.get("frege_baseline") else
                     "实分析 · Lean 隔离编译自检" if plan.get("analysis_mathlib") else
                     "实分析任务队列 · 分片 " + str(plan["shard"]+1) if plan.get("queue_node") else
                     "按需 Lean 独立核验 · 30 vCPU" if plan.get("lean_demand") else
                     "历史云端值守与独立复编 · 30 vCPU" if plan.get("machine")=="n2-custom-30-245760" else
                     "64 vCPU 创建失败 · 无实例" if plan.get("verification") else
                     "历史云端值守与研究队列" if plan.get("office") else
                     "云端独立验收" if plan.get("reviewers") else
                     "四段覆盖计数实验" if plan.get("overlap") else
                     "多方向智能体实验" if plan.get("diverse") else
                     "分支策略智能体实验" if plan.get("agents") else
                     "双变量消解检查" if plan.get("branch") else "有限宽度消解实验")
            cap = plan.get("budget_usd")
            batches.append(dict(kind="VM", origin=origin(job), by=job.get("approved_by"),
                                at=job.get("time", 0), title=title, estimate_usd=estimate,
                                accrued=accrued,
                                cap=round(cap*1e9) if cap is not None else None))
    registered = sum(g["spent"] for g in groups)
    return {
        "institute": institute_costs.summary(lab, registered, batches, now),
        "batches": sorted(batches, key=lambda b: b["at"], reverse=True),
        "cloud_count": len(cloud_estimates),
        "cloud_estimate_usd": sum(cloud_estimates),
        "approvals": len(approvals),
        "approved_cap": sum(cap for _, _, cap in approvals),
        "latest_approved": latest,
        "groups": groups,
        "spent": registered,
        "held": sum(g["held"] for g in groups),
    }


def snapshot(root=ROOT):
    spent, held, calls = ledger(root / "review")
    stages, rows = [], []
    goals = {}
    for name in STAGES:
        folder = root / name
        tasks = read(folder / "schedule.json")["schedule"]
        pairs = {}
        done = running = 0
        for task in tasks:
            if not re.fullmatch("[0-9a-f]{24}", task["id"]):
                raise ValueError("Bad case id")
            goal = name, task["pair"]
            if name != "pilot":
                goals.setdefault(goal, None)
            path = folder / task["id"]
            if not (path / "start.json").exists():
                continue
            pair, mode = task["pair"], task["mode"]
            row = {
                "stage": name,
                "pair": pair,
                "mode": mode,
            }
            if (path / "end.json").exists():
                result = read(path / "outcome.json")
                grade = read(path / "grade.json")
                criteria = task["criteria"]
                # P2 credits a strict improvement. A designated refutation
                # or a formal proof needs P3 under the frozen grading rules.
                threshold = 2 if "lower" in criteria and "refute" not in criteria else 3
                if name != "pilot" and grade["level"] >= threshold:
                    at = result["graded_at"] if "graded_at" in result else read(path / "end.json")
                    if goals[goal] is None or at < goals[goal]:
                        goals[goal] = at
                attempts = result["attempts"]
                cost, hold, n = (
                    result["cost"],
                    result.get("held_nusd", 0),
                    len(attempts),
                )
                row.update(
                    time=result["finish"],
                    level=grade["level"],
                    http=attempts[-1].get("http_status") if attempts else None,
                )
                if grade.get("witness"):
                    row.update(witness=grade["witness"], score=grade["score"])
                elif grade["level"] == 3 and "lean" in task["criteria"]:
                    proof = read(path / "blind.json")
                    row.update(lean=proof["lean"], term=proof["term"])
                pairs.setdefault(pair, {})[mode] = (
                    grade["level"],
                    Fraction(grade["score"]),
                )
                done += 1
            else:
                row["time"] = read(path / "start.json")
                cost, hold, n = ledger(path)
                running += 1
            spent += cost
            held += hold
            calls += n
            rows.append(dict(row, cost=cost, calls=n, held=hold))
        scores = [0, 0, 0]
        for group in pairs.values():
            if len(group) == 2:
                a = group["team"]
                b = group.get("solo", group.get("author"))
                scores[0 if a > b else 1 if a == b else 2] += 1
        stages.append(
            {
                "name": name,
                "total": len(tasks),
                "done": done,
                "open": running,
                "scores": scores,
            }
        )

    rows.sort(key=lambda r: r["time"], reverse=True)
    now = time.time()
    start = read(root / "start") if (root / "start").exists() else None
    end = now
    if (root / "series-end.json").exists():
        end = read(root / "series-end.json")["ended"]
        state = "complete"
    elif (root / "HALT_HOSTED").exists():
        state = "halt"
    elif (root / "STOP").exists():
        state = "stop"
    elif (root / "resume.json").exists() and now >= read(root / "resume.json")[
        "deadline"
    ] - 300:
        state = "deadline"
    elif any(s["open"] for s in stages):
        state = "started"
    else:
        state = "idle"
    notes = {
        k: (BASE / "docs" / v).stat().st_mtime
        for k, v in NOTES.items()
        if (BASE / "docs" / v).is_file()
    }
    activity = {
        name: max(
            (f.stat().st_mtime for f in (root.parent / name).glob("*") if f.is_file()),
            default=None,
        )
        for name in ("lower", "upper")
    }
    latest = research_bounds(BASE / "docs")
    costs = finances(root.parent, spent, held, calls, now=now)
    before, after = root / "interim-audit.json", root / "final-audit.json"
    if before.is_file() and after.is_file():
        first, last = (read(p)["summary"] for p in (before, after))
        costs["resumed_nusd"] = last["cost_nusd"] - first["cost_nusd"]
        costs["timeout_reserve_nusd"] = last["held_nusd"]
    return {
        "proof": proof_snapshot(read(BASE / "dashboard/proof.json")),
        "metrics": goal_metrics(goals, spent, start, end, now),
        "finances": costs,
        "request": funding.view(root.parent / "funding"),
        "cloud": cloud_trial.view(root.parent / "cloud-trial"),
        "activity": activity,
        "bounds": latest,
        "stages": stages,
        "rows": rows,
        "spent": spent,
        "held": held,
        "calls": calls,
        "time": now,
        "state": state,
        "notes": notes,
        "earlier": list(earlier_results(root.parent)),
    }


# Page refreshes can overlap when two orders are settling. Merge concurrent
# reads of identical reports. Never retain results for a later poll, budget
# decision, or proof-dial read.
_reads = {}
_read_guard = Lock()
_read_slot = Lock()


def _report_bytes(key, build):
    """Share the encoded response only while identical requests overlap."""
    with _read_guard:
        pending = _reads.get(key)
        if pending is None:
            pending = _reads[key] = Future()
            owner = True
        else:
            owner = False
    if owner:
        try:
            with _read_slot:
                report = build()
            pending.set_result(json.dumps(
                report, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode())
        except BaseException as error:
            pending.set_exception(error)
        finally:
            with _read_guard:
                del _reads[key]
    return pending.result()


def _paper_cycle():
    """Only publish counts from the latest local patrol, never private drafts."""
    try:
        proposal = json.loads((BASE / ".lab/night-watch/organization.json").read_bytes())["proposal"]
        info = proposal["paper_impact"]
        at = proposal["at"]
        counts = info["counts"]
        if type(at) not in (int, float) or not 0 < at <= time.time() + 5:
            return None
        result = {k: counts.get(k, 0) for k in ("assess", "formalize", "verify", "release")}
        # Never mix the legacy Stage 6 counters into the knowledge branch.
        pool = {k: info["pool_counts"][k] for k in
                ("assess", "deepen", "merge", "formalize", "verify", "release", "closed", "hold")}
        result.update(pool_assess=info["pool_assess"], pool_total=info["pool_total"])
        intake = info["last_intake"]
        transfers = info.get("transfers")
        if (all(type(n) is int and n >= 0 for n in (*result.values(), *pool.values()))
                and sum(pool.values()) == result["pool_total"]
                and pool["assess"] == result["pool_assess"]
                and type(intake) in (int, float) and 0 <= intake <= time.time() + 5):
            result["transfers"] = {
                key: stamp for key, stamp in (transfers.items() if isinstance(transfers, dict) else ())
                if key in ("collect", "verify", "compare", "audit", "publish")
                and type(stamp) in (int, float) and 0 < stamp <= time.time() + 5
            }
            return dict(result, at=at, pool_counts=pool, last_intake=intake)
    except (KeyError, TypeError, ValueError, OSError, AttributeError):
        pass
    return None


def _architecture():
    from tools import knowledge_view, opengoat
    return dict(at=time.time(), knowledge_feed=knowledge_view.read(),
                opengoat=opengoat.dashboard_snapshot())


def _dispatch_paused(root):
    """The operator switch is independent of scheduler health and budget holds."""
    if not root.is_dir() or root.is_symlink():
        return None
    try:
        marker = (root / "PAUSE").lstat()
    except FileNotFoundError:
        return False
    # Only the documented empty marker can be removed from the dashboard.
    if stat.S_ISREG(marker.st_mode) and marker.st_size == 0:
        return True
    return None


def _set_dispatch_paused(paused):
    from tools import research_pools

    root = research_pools.home()
    with _dispatch_lock:
        current = _dispatch_paused(root)
        if current is None:
            raise ValueError("Dispatch switch unavailable")
        if current == paused:
            return
        marker = root / "PAUSE"
        if paused:
            marker.touch(mode=0o600, exist_ok=False)
        else:
            # Never queue a paid resume for a disconnected scheduler.
            if research_pools.snapshot(root)["state"] not in ("running", "paused"):
                raise ValueError("Scheduler unavailable")
            marker.unlink()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        if (
            self.path not in ("/api/decision", "/api/cloud-decision", "/api/research-pools")
            or host not in (f"localhost:{port}", f"127.0.0.1:{port}")
            or self.headers.get("Origin") != "http://" + host
            or self.headers.get("Content-Type") != "application/json"
            or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
            or not secrets.compare_digest(
                self.headers.get("X-Lab-Token", "").encode(),
                (POOL_TOKEN if self.path == "/api/research-pools" else TOKEN).encode()
            )
        ):
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 512:
                return self.send_error(400)
            data = json.loads(self.rfile.read(length))
            if self.path == "/api/research-pools":
                if data not in ({"action": "stop"}, {"action": "start"}):
                    return self.send_error(400)
                _set_dispatch_paused(data["action"] == "stop")
            else:
                if not isinstance(data, dict) or set(data) != {"key", "choice"}:
                    return self.send_error(400)
                # Old tabs promised that "approved" would only record consent.
                # Require the new explicit combined action for a paid dispatch.
                choices = {"approve_and_start": "approved", "declined": "declined"}
                trial = cloud_trial if self.path == "/api/cloud-decision" else funding
                trial.action(data["key"], choices[data["choice"]])
        except (ValueError, KeyError, TypeError, OSError, sqlite3.Error):
            return self.send_error(409)
        self.send_response(204)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_GET(self):
        port = self.server.server_port
        if self.headers.get("Host") not in (f"localhost:{port}", f"127.0.0.1:{port}"):
            return self.send_error(403)
        path = urlsplit(self.path).path
        try:
            if path == "/api/status":
                status = snapshot()
                # Older tabs render any non-null proposal as an active card.
                for key in ("request", "cloud"):
                    if (status.get(key) or {}).get("state") != "pending":
                        status[key] = None
                data = json.dumps(status).encode()
                mime = "application/json"
            elif path == "/api/publication":
                # Publication has its own patrol and stays visible if dispatch is offline.
                data = json.dumps(_paper_cycle()).encode()
                mime = "application/json"
            elif path == "/api/research-pools":
                from tools import research_flow, research_dispatch
                data = json.dumps(dict(research_dispatch.snapshot(), **research_flow.dashboard(),
                                       dispatch_paused=_dispatch_paused(research_dispatch.home()),
                                       papers=_paper_cycle()),
                                  ensure_ascii=False).encode()
                mime = "application/json"
            elif path == "/api/research-pools/samples":
                from tools import flow_samples
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True,
                                      max_num_fields=1, strict_parsing=True)
                except ValueError:
                    return self.send_error(400, "Invalid workflow stage")
                stage = params.get("stage", [""])[0]
                if stage not in flow_samples.STAGES:
                    return self.send_error(400, "Invalid workflow stage")
                data = json.dumps(dict(stage=stage, samples=flow_samples.samples(stage)),
                                  ensure_ascii=False).encode()
                mime = "application/json"
            elif path == "/api/architecture":
                data = _report_bytes(path, _architecture)
                mime = "application/json"
            elif path == "/api/research-updates":
                data = json.dumps(research_updates.feed(BASE), ensure_ascii=False).encode()
                mime = "application/json"
            elif path == "/api/proof":
                # The dial must remain available even if the experiment ledger is busy.
                proof = proof_snapshot(read(BASE / "dashboard/proof.json"))
                data = json.dumps({"proof": proof, "time": time.time()}).encode()
                mime = "application/json"
            elif path == "/api/budget-status":
                pending = any(p and p["state"] == "pending" for p in (funding.view(), cloud_trial.view()))
                data = json.dumps({"pending": pending}).encode()
                mime = "application/json"
            elif path == "/api/calls":
                from tools import call_status, request_throughput
                hours = parse_qs(urlsplit(self.path).query).get("hours", ["24"])[0]
                if hours not in ("1", "6", "24"):
                    return self.send_error(400)
                def calls_for_period():
                    closed = {}
                    report = call_status.snapshot(ROOT.parent, hours=int(hours), closed_reports=closed)
                    report["throughput"] = request_throughput.summary(ROOT.parent, report["time"], closed_reports=closed)
                    return report
                data = _report_bytes((path, hours), calls_for_period)
                mime = "application/json"
            elif path == "/api/theorem-graph":
                from tools import theorem_graph
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=1)
                    result = theorem_graph.query(params)
                except ValueError:
                    return self.send_error(400, "Invalid graph query")
                except LookupError:
                    return self.send_error(404, "Unknown graph entry")
                data = json.dumps(result, ensure_ascii=False).encode()
                mime = "application/json"
            elif path == "/api/literature":
                from tools.provenance import external
                data = json.dumps([external(row) for row in catalog()], ensure_ascii=False).encode()
                mime = "application/json"
            elif path == "/notes/roadmap":
                self.send_response(302)
                self.send_header("Location", "/#roadmap")
                self.end_headers()
                return
            elif path in PAGES:
                mime = "text/html"
                data = dashboard_page(path)
            elif path in ASSETS:
                mime = ASSETS[path]
                data = (BASE / "dashboard" / path[1:]).read_bytes()
            elif path.startswith("/api/cloud-source/"):
                key = path.removeprefix("/api/cloud-source/")
                if key != (cloud_trial.view() or {}).get("key"):
                    return self.send_error(404)
                data = cloud_trial.source(key).encode()
                mime = "text/plain"
            elif path.startswith("/api/proposal/"):
                _, _, _, key, name = path.split("/")
                if (
                    key != funding.read(funding.ROOT / "current.json")
                    or name not in funding.PROPOSAL_FILES
                ):
                    return self.send_error(404)
                _, plan = funding.load(funding.ROOT, key)
                data = plan["files"][name].encode()
                mime = "text/plain"
            elif path == "/notes/lemma":
                data = (BASE / "proofs/WidthFive.lean").read_bytes()
                mime = "text/plain"
            elif path in ("/notes/" + key for key in NOTES):
                data = (BASE / "docs" / NOTES[path.split("/")[-1]]).read_bytes()
                mime = "text/plain"
            else:
                return self.send_error(404)
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            return self.send_error(503, "Evidence unavailable")
        self.send_response(200)
        self.send_header("Content-Type", mime if mime.startswith("image/") else mime + "; charset=utf-8")
        if path == "/api/status":
            self.send_header("X-Lab-Token", TOKEN)
        elif path == "/api/research-pools":
            self.send_header("X-Lab-Token", POOL_TOKEN)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            # Navigation can cancel an in-flight dashboard refresh.
            self.close_connection = True

    def log_request(self, code="-", size="-"):
        if code != 200:
            super().log_request(code, size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        funding.recover_start()
        cloud_trial.recover_start()
        for trial in (funding, cloud_trial):
            budget_policy.approve_pending(trial, cloud=trial is cloud_trial)
        from tools import cost_usage
        cost_usage.start(ROOT.parent)
        server.serve_forever()
