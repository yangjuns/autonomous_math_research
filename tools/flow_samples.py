"""Read-only question and conclusion samples for the workflow diagram."""

import sqlite3
import time

from lab.providers import parse
from tools import (
    english_topics,
    lean_knowledge,
    lean_pool,
    pool_topics,
    research_pools,
    review_integrity,
)

# Queue entries come from the receipt that admitted the question.
QUEUES = {"candidates": "screen", "ready": "research"}
LEAN = {"formalize", "cloud", "audit"}
STAGES = {*research_pools.TASK, *QUEUES, *LEAN, "knowledge"}
LIMIT = 3


def _sample(uid, at, fields):
    if not lean_pool.SHA.fullmatch(uid) or not 0 < at <= time.time() + 5:
        raise ValueError("invalid sample identity")
    if not all(
        english_topics._safe(text) or pool_topics._safe(text) for _, text in fields
    ):
        raise ValueError("unsafe sample")
    return {
        "id": uid[:10],
        "at": at,
        "fields": [{"label": label, "text": text} for label, text in fields],
    }


def _research(stage, row):
    result = parse(row["result"])
    if result["state"] != "done":
        return None
    answer = result["answer"]
    request = parse(row["request"])
    proposal = answer if stage in ("thinker", "candidates") else request["proposal"]
    topics = (
        english_topics if proposal["claim"] == "Conjecture proposed" else pool_topics
    )
    design = topics._proposal(proposal)
    if design["goal"] != row["goal"]:
        raise ValueError("mismatched question")

    question = "问题"
    if stage in QUEUES:
        waiting = row["stage"] == QUEUES[stage] and row["state"] == "waiting"
        question = "排队中的问题" if waiting else "历史入队问题"
    fields = [("题目", design["title"]), (question, design["goal"])]
    if stage in ("screen", "ready"):
        fields.append(("筛题结论", answer["claim"]))
    elif stage == "research":
        fields.append(("研究结论", answer["claim"]))
    elif stage == "review":
        fields.append(("送审结论", request["previous"]["claim"]))
        fields.append(("终审结论", answer["claim"]))
    return _sample(row["uid"], row["at"], fields)


def _rows(db, stage):
    if stage in LEAN:
        # Use only the original input to formalization. The result and the
        # audit request contain source code and need never leave SQLite.
        return db.execute(
            """
            SELECT j.uid,c.at,c.request
            FROM lean_calls c JOIN lean_jobs j USING(uid)
            WHERE c.stage='formalize'
              AND (?='formalize' OR j.fragment IS NOT NULL)
              AND (? != 'audit' OR j.stage='audit')
            ORDER BY c.rowid DESC LIMIT 24""",
            (stage, stage),
        )
    operation = {
        "candidates": "thinker",
        "ready": "screen",
        "research": "research[1-8]",
    }.get(stage, stage)
    return db.execute(
        """
        SELECT j.uid,j.stage,j.state,j.goal,c.at,c.request,c.result
        FROM pool_calls c JOIN pool_jobs j USING(uid)
        WHERE c.operation_stage GLOB ? AND j.goal IS NOT NULL
          AND (? != 'ready' OR j.priority BETWEEN 1 AND 10)
        ORDER BY (j.stage=? AND j.state='waiting') DESC, c.rowid DESC LIMIT 24
        """,
        (operation, stage, QUEUES.get(stage, "")),
    )


def samples(stage):
    if stage not in STAGES:
        raise ValueError("invalid workflow stage")
    if stage == "knowledge":
        known = lean_knowledge.search()
        if known["incomplete"] and not known["items"]:
            raise ValueError("knowledge unavailable")
        return [
            {
                **_sample(
                    r["uid"],
                    r["verified_at"],
                    [
                        ("问题", r["goal"]),
                        ("已核结论", r["claim"]),
                    ],
                ),
                "origin": r.get("origin", "unknown"),
                "channel": r.get("channel", "unknown"),
                "authorship": r.get("authorship", "unknown"),
            }
            for r in known["items"][:LIMIT]
        ]

    root = lean_pool.home() if stage in LEAN else research_pools.home()
    items = []
    with review_integrity._ledger(root) as db:
        db.row_factory = sqlite3.Row
        for row in _rows(db, stage):
            try:
                if stage in LEAN:
                    request = parse(row["request"])
                    item = _sample(
                        row["uid"],
                        row["at"],
                        [
                            ("问题", request["goal"]),
                            ("送验结论", request["research"]["claim"]),
                        ],
                    )
                else:
                    item = _research(stage, row)
            except (ValueError, KeyError, TypeError, IndexError, RecursionError):
                continue  # One malformed receipt must not disclose raw content.
            if item:
                items.append(item)
            if len(items) == LIMIT:
                break
    return items
