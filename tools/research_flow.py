"""Read-only stage counts and recent transitions for the live diagram."""

import math
import sqlite3
import time

from tools import lean_pool, research_pools, review_integrity

RESEARCH = ("thinker", "screen", "research", "review")
LEAN = ("formalize", "audit")
ERRORS = (
    sqlite3.Error,
    OSError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    RuntimeError,
)


def _cloud(now):
    """Count only started tasks in a fresh, validated on-demand worker receipt."""
    from tools import lean_demand as demand

    state = demand._read(demand.handoff.path())
    if not state["orders"]:
        return 0
    folder, plan, job = demand._invoice(state["orders"][-1])
    if not demand._pool_batch(plan["tasks"]) or job["state"] != "sent":
        return 0
    path = folder / job["run"] / "receipt.json"
    if not path.is_file():
        return 0
    row = demand._read(path)
    demand._check(folder, plan, job, row, now)
    if now >= job["expires"] or now - row["at"] > demand.queue.FRESH:
        return None
    return len(row["active"])


def _sample(root, now, *, lean):
    stages = LEAN if lean else RESEARCH
    jobs, calls, step = (
        ("lean_jobs", "lean_calls", "stage")
        if lean
        else ("pool_jobs", "pool_calls", "operation_stage")
    )
    with review_integrity._ledger(root) as db:
        db.execute("BEGIN")
        active = dict.fromkeys(stages, 0)
        for stage, n in db.execute(
            f"SELECT stage,count(*) FROM {jobs} WHERE state='busy' GROUP BY stage"
        ):
            if stage in active:
                active[stage] = n
        # Match a terminal verdict only to its final step. Earlier research
        # turns on the same question can have different outcomes.
        recent = db.execute(f"""
            SELECT c.at,c.{step},j.state,j.stage,{("0" if lean else "j.step")},j.changed
            FROM {calls} c JOIN {jobs} j USING(uid) ORDER BY c.rowid DESC LIMIT 12""").fetchall()
        events = []
        # A new task's dispatch time also records the moment its queue
        # released it. A follow-up does not dequeue a second question.
        if not lean:
            for at, stage in db.execute(
                """
                SELECT changed,stage FROM pool_jobs WHERE state='busy'
                AND (stage='screen' OR (stage='research' AND step=1))
                AND changed>=?""",
                (now - 15,),
            ):
                events.append(
                    (at, "candidates" if stage == "screen" else "ready", "done")
                )
        else:
            for (at,) in db.execute(
                """
                SELECT changed FROM lean_jobs WHERE stage='audit' AND state IN ('waiting','busy')
                AND receipt IS NOT NULL AND reason IS NULL AND changed>=?""",
                (now - 15,),
            ):
                events.append((at, "cloud", "done"))
        for at, operation, state, current, number, changed in recent:
            stage = (
                "research"
                if operation in {f"research{i}" for i in range(1, 9)}
                else operation
            )
            if stage not in stages:
                continue
            last = operation == (
                f"research{number}" if current == "research" else current
            )
            outcome = state if last and state in ("failed", "rejected") else "done"
            if lean and stage == "audit" and outcome == "failed":
                at = changed
            # Only a final research turn hands off to review. Earlier turns
            # continue under the same UID without traversing this edge.
            if (
                stage == "research"
                and outcome == "done"
                and (current != "review" or operation != f"research{number}")
            ):
                continue
            events.append((at, stage, outcome))
        for at, stage, state in db.execute(f"""SELECT changed,stage,state FROM {jobs}
            WHERE state IN ('verified','held') OR (state='failed' AND
            (stage='cloud' OR reason LIKE 'retired_unsettled_%')) ORDER BY changed DESC LIMIT 12"""):
            if state == "verified" and lean:
                events.append((at, "knowledge", "verified"))
            elif stage in stages or (lean and stage == "cloud"):
                events.append((at, stage, state))
        retained = db.execute(
            f"SELECT count(*) FROM {jobs} WHERE reason GLOB 'retired_unsettled_*'"
        ).fetchone()[0]
        if lean:
            pending = db.execute(
                "SELECT 1 FROM lean_jobs WHERE stage='cloud' AND state='waiting' LIMIT 1"
            ).fetchone()
            try:
                active["cloud"] = _cloud(now) if pending else 0
            except ERRORS:
                active["cloud"] = None
    return active, events, retained


def snapshot():
    now = time.time()
    stages, events, retained = {}, [], 0
    for root, lean in ((research_pools.home(), False), (lean_pool.home(), True)):
        try:
            active, latest, n = _sample(root, now, lean=lean)
            stages.update(active)
            events.extend(
                (at, k, s)
                for at, k, s in latest
                if type(at) in (int, float) and math.isfinite(at) and 0 < at <= now + 5
            )
            if not lean:
                retained = n
        except ERRORS:
            stages.update(dict.fromkeys((*LEAN, "cloud") if lean else RESEARCH, None))
            if not lean:
                retained = None
    return {
        "at": now,
        "stages": stages,
        "retained": retained,
        "events": [
            {"at": at, "stage": k, "outcome": s}
            for at, k, s in sorted(events, reverse=True)[:12]
        ],
    }


def dashboard():
    """Only count admissions the private knowledge reader can still verify."""
    lean = lean_pool.snapshot()
    flow = snapshot()
    if (
        lean["totals"]["verified"]
        or lean["totals"]["failed"]
        or any(e["stage"] == "knowledge" for e in flow["events"])
    ):
        from tools import lean_knowledge

        known = lean_knowledge.search()
        stamps = {row["verified_at"] for row in known["items"]}
        rechecked = {
            row["verified_at"] for row in known["items"] if row.get("rechecked")
        }
        flow["events"] = [
            dict(e, stage="knowledge", outcome="verified")
            if e["stage"] == "audit"
            and e["outcome"] == "failed"
            and e["at"] in rechecked
            else e
            for e in flow["events"]
            if e["stage"] != "knowledge" or e["at"] in stamps
        ]
        if rechecked:
            lean["totals"]["failed"] = max(0, lean["totals"]["failed"] - len(rechecked))
            lean["reason"] = (
                lean["reason"]
                + f" 原始回执重新核验通过 {len(rechecked)} 项，已计入知识库。"
            ).strip()
        if (
            lean["totals"]["verified"] + len(rechecked) != len(known["items"])
            or known["incomplete"]
        ):
            lean["reason"] = (
                lean["reason"] + " 部分入库记录待核对，已从可检索数量中排除。"
            ).strip()
        lean["totals"]["verified"] = len(known["items"])
    return {"lean": lean, "flow": flow}
