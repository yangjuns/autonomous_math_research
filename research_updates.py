"""Local research notes, separate from the Lean-verified publication list."""

import json
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import cloud_office
import cloud_trial
import director_model
from tools import research_pipeline, research_successors, vm_registry, vm_reviewers

LA = ZoneInfo("America/Los_Angeles")


def read(path):
    return json.loads(path.read_bytes())


def cloud_updates(root):
    for path in root.glob("*/job.json"):
        try:
            job = read(path)
            if job.get("decision") != "approved" or job.get("key") != path.parent.name:
                continue
            if not job.get("instance_id"):
                continue
            state = job["state"]
            plan = read(path.with_name("plan.json"))
            if plan.get("agents") is not True:
                continue
            if plan.get("verification"):
                yield dict(at=datetime.fromtimestamp(job["started"], LA).isoformat(),
                           kind="复编记录", title="云机启动公开成果复编",
                           text="核对既有版本的 Lean 证明。复编不计为新增论文或证明进度。",
                           href="/architecture", link="查看研究流程")
                continue
            if plan.get("office"):
                yield dict(at=datetime.fromtimestamp(job["started"], LA).isoformat(),
                           kind="云端调度", title="历史记录 · 云端研究队列启动",
                           text="记录原研究队列的启动时间。交稿和复查完成均需另行核验。",
                           href="/architecture", link="查看研究流程")
                continue
            if plan.get("reviewers"):
                if state == "running":
                    yield dict(at=datetime.fromtimestamp(job["started"], LA).isoformat(),
                               kind="独立验收", title="验证审计部已启动独立验收",
                               text="各方向分别检查交付风险，再根据复核反馈选择处置意见。",
                               href="/architecture", link="查看研究流程")
                elif state == "finished" and job.get("status") == "found":
                    yield dict(at=datetime.fromtimestamp(job["ended"], LA).isoformat(),
                               kind="独立验收", title=f"{plan['sessions']} 个方向已完成独立验收流程",
                               text="处置意见用于判断交付还缺哪些证据。数学结论仍需单独核验。",
                               href="/research", link="研究方向")
                continue
            if state == "running":
                yield dict(at=datetime.fromtimestamp(job["started"], LA).isoformat(),
                           kind="云端实验", title="四段覆盖计数实验已启动" if plan.get("overlap") else "五个方向并行试验" if plan.get("diverse") else "3-SAT 分支策略实验已启动",
                           text=plan["summary"].split("每组最多")[0], href="/architecture", link="查看研究流程")
            elif state == "finished" and job.get("status") == "found":
                rows = read(path.with_name("result.json"))["reports"]
                if len(rows) != plan.get("sessions", 10):
                    continue
                if plan.get("overlap"):
                    improved = sum(r["trials"][1]["covered"] > r["trials"][0]["covered"] for r in rows)
                    yield dict(at=datetime.fromtimestamp(job["ended"], LA).isoformat(), kind="实验复核",
                               title=f"四段覆盖计数 · {2*len(rows)} 个布局已逐项复算",
                               text=f"{len(rows)} 组中有 {improved} 组第二次覆盖数更高。仅比较选中的布局，未证明最优性。",
                               href="/research", link="研究资料")
                    continue
                if plan.get("diverse"):
                    yield dict(at=datetime.fromtimestamp(job["ended"], LA).isoformat(),kind="实验复核",
                               title="五个方向的 400 个样例已逐项复算",
                               text="整数平分、三维匹配、图团、三染色、奇偶查询各 80 个样例。有限搜索结果仍需独立论证。",
                               href="/research",link="研究方向")
                    continue
                blind = "holdout" in rows[0]
                series = [r["holdout"] for r in rows] if blind else rows
                base = [v for row in series for v in row["base"]]
                chosen = [v for row in series for v in (row["selected"] if blind else row["trials"][1]["splits"])]
                worse = sum(x > y for x, y in zip(chosen, base, strict=True))
                title = f"3-SAT · {len(base)} 个{'盲测' if blind else '选规则'}样本已复算"
                fixed = f'固定规则 10 用了 {sum(sum(r["fixed"]) for r in series):,} 次，' if blind else ''
                note = (f"原规则共分支 {sum(base):,} 次，{fixed}各组末次选择共 {sum(chosen):,} 次。"
                        f"其中 {worse} 例比原规则分支更多。结果只适用于这批输入。")
                yield dict(at=datetime.fromtimestamp(job["ended"], LA).isoformat(),
                           kind="实验复核", title=title, text=note, href="/research#branch-replay", link="研究方向")
        except (OSError, ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
            continue


def _office_snapshot(root, now):
    """Read only the approved office's telemetry. Never open its archive or inbox."""
    try:
        folder, _, job = cloud_office.lease(root)
        data = read(folder / "mirror.json")
        at, sessions = data["at"], data["sessions"]
        if (type(at) in (int, float) and 0 <= job["started"] <= at <= now + 5
                and type(job["expires"]) in (int, float) and job["started"] < job["expires"] < 10**11
                and isinstance(sessions, list) and job.get("instance_id")):
            # Use the same lease and heartbeat limits as director_model.status.
            live = (job["state"] == "running" and now < job["expires"] and now - at <= 35
                    and not (folder / "retired-qwen.json").exists())
            return live, at, job["started"], sessions, job["expires"], data.get("pool")
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        pass
    return False, None, None, [], None, None


def _review_stages(root, now):
    """Read accepted metadata only. No VM critique is copied into the feed."""
    for path in root.glob("*/sessions.json"):
        batch = path.parent.name
        try:
            folder, plan = cloud_trial._load(root, batch)
            if plan.get("reviewers") is not True or plan.get("agents") is not True:
                continue
            job = read(folder / "job.json")
            if (job.get("key") != batch or job.get("decision") != "approved"
                    or not job.get("instance_id") or job["state"] not in ("running", "finished")
                    or (job["state"] == "finished" and job.get("status") != "found")):
                continue
            data = read(path)
            if not vm_registry.validate(data, job["started"], now, limit=plan["sessions"], max_calls=2):
                continue
            if job["state"] == "finished" and not data["at"] <= job["ended"] <= now:
                continue
            live = (job["state"] == "running" and now - data["at"] <= 35
                    and now < job["started"] + plan["minutes"] * 60
                    and read(root / "current.json") == batch)
            for i, start, calls, end, success in data["rows"]:
                # The ID binds the direction and the exact issue, even if labels change.
                if plan["problem_ids"][i] != vm_reviewers.INPUT_IDS[i]:
                    continue
                key = vm_reviewers.CARDS[i][0]
                if end is None and live:
                    yield key, batch, start, None
                elif success and calls == 2:
                    try:
                        receipt = read(folder / f"review-{i:02}.json")
                    except (OSError, ValueError):
                        continue
                    if vm_reviewers.valid_review(i, receipt):
                        yield key, batch, start, end
        except (OSError, KeyError, TypeError, ValueError, AttributeError, IndexError):
            continue


def _add_reviews(root, now, latest, rows):
    try:
        reviews = read(root.parent.parent / "dashboard/direction_reviews.json")
    except (OSError, ValueError):
        reviews = {}
    for key, batch, start, end in _review_stages(root, now):
        if key not in latest:
            continue
        _, phase, _, audit_end = latest[key]
        if phase != "reviewed" or start < audit_end:
            continue
        row = rows[key]
        if end is None:
            row.update(phase="accepting", started=datetime.fromtimestamp(start, LA).isoformat(), ended=None)
            continue
        note = reviews.get(key) if isinstance(reviews, dict) else None
        if (isinstance(note, dict) and note.get("batch") in (batch, batch[:12])
                and note.get("audit_end") == audit_end
                and all(isinstance(note.get(k), str) and note[k].strip() for k in ("verdict", "reason"))):
            row.update(phase="classified", verdict=note["verdict"], reason=note["reason"],
                       started=datetime.fromtimestamp(start, LA).isoformat(),
                       ended=datetime.fromtimestamp(end, LA).isoformat())


def resident_activity(sessions, started, at, now):
    """Separate current research and registered QC on the same VM slots."""
    research, qc = set(), set()
    for row in sessions:
        if not isinstance(row, dict):
            continue
        key, start = row.get("id"), row.get("start")
        if (not isinstance(key, str) or not key.startswith("resident/") or not key.partition("/")[2].strip()
                or "/attempt/" in key or row.get("state") != "running" or "end" not in row or row["end"] is not None
                or type(start) not in (int, float) or not started <= start <= at
                or not 0 <= now - start <= 1235):
            continue
        if key.startswith(director_model.QC_PREFIX):
            # Malformed QC records must never fall through into research.
            if director_model.quality_post(row):
                qc.add(key)
        else:
            research.add(key)
    return research, qc


def parallel_updates(root, directions, now):
    online, at, lease_start, sessions, expires, pool_info = _office_snapshot(root, now)
    latest = {}
    busy = set()
    resident, qc = resident_activity(sessions, lease_start, at, now) if online else (set(), set())
    for row in sessions:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        # Match only the current IDs. Historical /attempt/<time> rows are retired.
        stage, _, key = row["id"].partition("/")
        start, end, state = row.get("start"), row.get("end"), row.get("state")
        if type(start) not in (int, float) or not lease_start <= start <= at:
            continue
        if online and state == "running" and "end" in row and end is None:
            if re.fullmatch(r"inbox/[a-zA-Z0-9_-]+/(?:plan|reply|0|1)", row["id"]):
                busy.add(row["id"])
        if stage not in ("topic", "audit") or key not in directions:
            continue
        if state == "running" and "end" in row and end is None:
            phase = ("audit" if stage == "audit" else "research") if online else "stale"
        elif type(end) in (int, float) and start <= end <= at:
            if state == "done":
                phase = "reviewed" if stage == "audit" else "submitted"
            elif state in ("failed", "interrupted"):
                phase = state
            else:
                continue
        else:
            continue
        rank = (start, stage == "audit", end is not None)
        if key not in latest or rank > latest[key][0]:
            latest[key] = (rank, phase, start, end)

    def iso(t):
        return datetime.fromtimestamp(t, LA).isoformat() if t is not None else None

    rows = {}
    for key, direction in directions.items():
        _, phase, start, end = latest.get(key, (None, "waiting", None, None))
        rows[key] = dict(key=key, label=direction["label"], phase=phase,
                         started=iso(start), ended=iso(end), next=direction["next"])
    _add_reviews(root, now, latest, rows)
    duty = dict(slots=2 if online else 0, busy=min(2, len(busy)), expires=iso(expires))
    # The VM supplies one shared waiting count. Only started sessions have a role.
    pool = None
    if (online and expires - now > 1200 and isinstance(pool_info, dict)
            and type(pool_info.get("slots")) is int and pool_info["slots"] == 10
            and type(pool_info.get("queued")) is int and pool_info["queued"] >= 0
            and len(resident) + len(qc) <= 10):
        pool = dict(slots=10, busy=len(resident), queued=pool_info["queued"], until=iso(expires - 1200))
        if qc:
            pool["qc"] = len(qc)
    # Show this generation independently of the preceding review decisions.
    # Look up operator-defined labels only. Do not expose model or inbox text.
    active = []
    for idx, (topic, label, author, reviewer, *questions) in enumerate(research_pipeline.CASES):
        writers = research_successors.WRITERS
        proposer = next(p for p in writers[idx % len(writers):]+writers if p not in (author, reviewer))
        for n in range(len(questions) * (1 + research_successors.DEPTH)):
            for stage, member, action in (("solve", author, "推导"), ("audit", reviewer, "审稿"),
                                          ("propose", proposer, "新前提")):
                if stage == "propose" and n < len(questions):
                    continue
                ident = research_pipeline.task_id(topic, n, stage)
                if f"resident/{ident}/{member}" in resident:
                    active.append(dict(key=topic, label=label, number=n+1, stage=action,
                                       owner=member))
    return dict(online=online, at=iso(at), rows=list(rows.values()), duty=duty, pool=pool,
                active=active)


def _research_records(base):
    """Keep historical results readable even when the current log is absent."""
    for name in ("director.json", "research-log.json"):
        try:
            records = read(base / "docs" / name)
        except FileNotFoundError:
            continue
        yield from records


def feed(base):
    directions = read(base / "dashboard/directions.json")
    reviews = read(base / "dashboard/proof.json")["reviews"]
    items = read(base / "dashboard/updates.json")
    root = base / ".lab/cloud-trial"
    items.extend(cloud_updates(root))
    if reviews and reviews[-1].get("finding"):
        r = reviews[-1]
        items.append(dict(at=r["at"], kind="证明复核", title="P vs NP · 最近一次复核",
                          text=r["finding"], href="/#roadmap", link="查看证明进度"))
    direction = directions.get("proof-front")
    for order in _research_records(base):
        if "appointment" not in order and "assessment_status" not in order:
            direction = directions.get(order.get("direction"), direction)
        if order.get("result") and order.get("report", True) and order.get("tasks"):
            items.append(dict(at=order.get("recorded_at", order["at"]), kind="研究简报",
                              title=order.get("headline", "本轮研究与核验"), text=order["result"],
                              href="/research", link="研究资料"))
    focus = {k: direction[k] for k in ("label", "next", "missing")} if direction else None
    now = datetime.now(timezone.utc)
    recent = {}
    for row in items:
        at = datetime.fromisoformat(row["at"])
        if at.tzinfo and at <= now:
            recent[at, row["title"]] = row
    return dict(items=[recent[k] for k in sorted(recent, reverse=True)[:30]], focus=focus,
                parallel=parallel_updates(root, directions, now.timestamp()))
