"""Read-only handover roster and reviewed P vs NP pace, independent of task timing."""

import itertools
from datetime import datetime

HANDOVER = "2026-12-15T22:44:14-08:00"
FORECAST_BASELINE = "2026-12-15T22:53:45-08:00"
LEAD = "9cb522be"
# Project session IDs, never nickname matches. The commissioning turn is not a hire.
MEMBERS = {
    "9f331b15": "3-SAT 极小反例",
    "4977b680": "临界图搜索",
    "a6f6b51c": "云计算与本机耗时对照",
    "4f529024": "团问题的对称剪枝",
    "c17cef2a": "布尔电路合成",
    "96295c52": "子集和构造",
    "b210c405": "分支搜索压力测试",
    "09b3bf07": "着色与回路构造",
    "6b918a7e": "消解宽度与停机条件",
    "f492bfc8": "独立复核消解论证",
}
RETIRED = frozenset(
    [
        "e5174652",
        "8aeb803a",
        "6f120d79",
        "6463a4d3",
        "3fe20e16",
        "6d97c0ab",
        "20e28002",
        "7d25209f",
        "c27289b0",
        "b53a925c",
    ]
)


def roster(agents):
    for a in agents:
        key = a["id"]
        if a.get("role") != "子 Agent":
            continue
        if key in MEMBERS and a.get("parent") == LEAD:
            a.update(
                team="current",
                department="效率部",
                task=MEMBERS[key],
                work="review" if key == "f492bfc8" else "research",
            )
        elif key in RETIRED and a["department"] == "效率部":
            a.update(team="retired")


def assessment(record, snapshot, handover=HANDOVER):
    """Freeze the last review at handover and measure signed net change since then."""
    start = datetime.fromisoformat(handover)
    reviews = record["reviews"]
    times = [datetime.fromisoformat(r["at"]) for r in reviews]
    if any(a >= b for a, b in itertools.pairwise(times)):
        raise ValueError("unordered proof reviews")
    before = [r for r, t in zip(reviews, times) if t <= start]
    if not before:
        raise ValueError("missing baseline review")
    base = snapshot(dict(record, reviews=before))
    latest = snapshot(record) if times[-1] > start else base
    report = {
        "overall_score": latest["speed_score"],
        "score_text": latest["display"]["proof-speed"],
        "forecast": latest["forecast"],
        "forecast_baseline": None,
        "handover": handover,
        "baseline_at": base["at"],
        "baseline": base["daily_points"],
        "reviewed_at": None,
        "daily_points": None,
        "change": None,
        "improved": None,
        "net_points": None,
        "members": list(MEMBERS),
    }
    for index, review in enumerate(reviews):
        if review["at"] == FORECAST_BASELINE:
            initial = snapshot(dict(record, reviews=reviews[:index + 1]))
            report["forecast_baseline"] = dict(at=initial["at"], **initial["forecast"])
            break
    if times[-1] > start:
        net = latest["points"] - base["points"]
        rate = net * 86400 / (times[-1] - start).total_seconds()
        change = rate - base["daily_points"]
        report.update(
            reviewed_at=latest["at"],
            daily_points=rate,
            change=change,
            net_points=net,
            improved=change > 0,
        )
    return report
