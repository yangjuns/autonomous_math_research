"""Resume the local frozen Step 4 series. Default mode audits without dispatch."""

import argparse
import fcntl
import http.client
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parent / ".lab/night"
RUNNER = ROOT / "runner"
FREEZE = "d1475a9f1ac3676b39d6385a06566a14a651863225b03ba1285e97d7bffd3a43"
STAGES = ("pilot", "initial", "extended", "ablation", "long")


def admission(exposure, active, cap, total):
    """Exposure includes full outstanding reservations for finished campaigns."""
    return exposure + (active + 1) * cap <= total


def accounting(attempts):
    spent = held = 0
    for a in attempts:
        cost = a["cost_nusd"]
        if a["breach"]:
            raise ValueError("provider breach")
        if cost is None:
            if (
                a is not attempts[-1]
                or a["decision"] != "stop"
                or a.get("error") != "timeout"
                or a["failure"] != "timeout"
            ):
                raise ValueError("unexpected unresolved operation")
            held += a["reservation_nusd"]
        else:
            if type(cost) is not int or not 0 <= cost <= a["reservation_nusd"]:
                raise ValueError("invalid charge")
            if "usage" in a and cost != a["usage"]["cost_nusd"]:
                raise ValueError("charge differs from usage")
            spent += cost
    return spent, held


_connect = http.client.HTTPSConnection.connect


def keepalive_connect(conn):
    _connect(conn)
    # Keep idle network state alive during long generation. Never resend HTTP.
    conn.sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE, 30)
    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPINTVL, 30)
    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPCNT, 16)


def schedule():
    f = c.read(ROOT / "freeze.json")
    assert c.digest(c.encode(f)) == FREEZE and dispatch.controller() == f["controller"]
    assert c.digest(Path("series.py").read_bytes()) == f["series"]
    assert series.check("pilot") == f["pilot"] and f["pilot"]["passed"]
    assert c.workers == 8 and c.total == 144_000_000_000 and c.cap == 6_500_000_000
    docs = {}
    for name in STAGES:
        doc = c.read(ROOT / name / "schedule.json")
        commit = (
            c.read(ROOT / "pilot-commit.json")
            if name == "pilot"
            else f["commits"][name]
        )
        assert c.digest(c.encode(doc)) == commit
        assert doc["cap"] == c.cap and doc["workers"] == c.workers
        assert name == "pilot" or doc["controller"] == f["controller"]
        docs[name] = doc
    return docs


def finish_timeout(p, item, s, status, spent, held):
    """Grade existing evidence only. Preserve null charges and the original stop."""
    assert held == c.provider.bound and status["stop"] == "invalid response: timeout"
    assert not any(
        r.get("failure") == "checker_disagreement" for r in status["records"]
    )
    plan = research._load(s, item["plan"])
    packet = arm.packet(s, item["plan"], plan, status)
    grade = blind.grade(packet, item["criteria"])
    end = s.sql("select max(settled) from model_calls").fetchone()[0]
    c.save(p / "blind.json", packet)
    c.save(p / "grade.json", grade)
    c.save(
        p / "outcome.json",
        {
            "stop": status["stop"],
            "finish": end,
            "cost": spent,
            "held_nusd": held,
            "attempts": status["attempts"],
            "plan": item["plan"],
            "graded_at": time.time(),
            "missing_formal": sum(
                r["role"] == "review"
                and r.get("answer", {}).get("decision") == "accept"
                and plan["objective"]["kind"] == "sat"
                for r in status["records"]
            ),
        },
    )
    # Exclude downtime between termination and offline grading from arm duration.
    c.save(p / "end.json", end)


def inspect_case(folder, item, recover=False):
    p = folder / item["id"]
    with closing(Store(p).db) as db:
        assert db.execute("pragma integrity_check").fetchone()[0] == "ok"
        assert db.execute("select paused from control").fetchone()[0]
        assert not (p / "budget.json").exists() or c.read(p / "budget.json") == {}
        count, cost, held, breach = db.execute(
            "select count(*),coalesce(sum(cost),0),coalesce(sum(bound) filter(where cost is null),0),coalesce(sum(breach),0) from model_calls"
        ).fetchone()
        assert not breach and cost + held <= c.cap
        if not (p / "start.json").exists():
            assert count == 0 and not (p / "end.json").exists()
            return None
    if not (p / "end.json").exists():
        s = Store(p)
        with closing(s.db):
            status = research.status(s, item["plan"])
            assert accounting(status["attempts"]) == (cost, held)
            assert held and status["stop"] == "invalid response: timeout"
            if recover:
                finish_timeout(p, item, s, status, cost, held)
            else:
                return cost, held, count
    r = c.read(p / "outcome.json")
    assert r["plan"] == item["plan"] and len(r["attempts"]) == count
    assert (
        accounting(r["attempts"]) == (cost, held) == (r["cost"], r.get("held_nusd", 0))
    )
    assert c.read(p / "grade.json")["level"] in (0, 2, 3)
    return cost, held, count


def worker(name, ident, until, restart):
    assert name in ("extended", "ablation", "long")
    doc = schedule()[name]
    item = next(i for i in doc["schedule"] if i["id"] == ident)
    p = ROOT / name / ident
    assert not (p / "end.json").exists() and not c.stopped()
    assert until <= min(c.read(p / "start.json") + doc["limit"], c.deadline - 90)
    http.client.HTTPSConnection.connect = keepalive_connect
    arm.execute(p, item["plan"], until, restart)


def run_case(name, item, limit):
    p = ROOT / name / item["id"]
    s = Store(p)
    try:
        assert (
            not (p / "start.json").exists()
            and not research.status(s, item["plan"])["calls"]
        )
        assert research._load(s, item["plan"])["mode"] == item["mode"]
        start = time.time()
        until = min(start + limit, c.deadline - 90)
        with (p / "start.json").open("x") as f:
            f.write(str(start))
        c.save(
            p / "budget.json",
            dict.fromkeys(["total_nusd", "daily_nusd", "per_job_nusd"], c.cap),
        )
        s.pause(False)

        def launch(restart):
            args = [
                sys.executable,
                "-u",
                str(HERE),
                "--worker",
                name,
                item["id"],
                str(until),
                str(int(restart)),
            ]
            return subprocess.run(
                args, check=False, timeout=max(1, until - time.time())
            ).returncode

        code = launch("core" in item["criteria"])
        if code == 75:
            (p / "restart").touch()
            code = launch(False)
        if code:
            status = research.status(s, item["plan"])
            if code != 1 or status["stop"] != "invalid response: timeout":
                raise RuntimeError(f"worker failed {code} at {p.name}")
            spent, held = accounting(status["attempts"])
            finish_timeout(p, item, s, status, spent, held)
        else:
            assert not model_calls.outstanding(s)
            c.save(
                p / "grade.json",
                blind.grade(c.read(p / "blind.json"), item["criteria"]),
            )
            c.save(p / "end.json", time.time())
    except BaseException:
        (ROOT / "HALT_HOSTED").touch()
        raise
    finally:
        s.pause(True)
        c.save(p / "budget.json", {})
        s.db.close()
    return inspect_case(ROOT / name, item)


def run_stage(name, doc, todo, exposure):
    active = {}
    with ThreadPoolExecutor(max_workers=c.workers) as pool:
        while todo or active:
            while (
                todo
                and len(active) < c.workers
                and not c.stopped()
                and admission(exposure, len(active), c.cap, c.total)
            ):
                case = todo.pop(0)
                active[pool.submit(run_case, name, case, doc["limit"])] = case["id"]
            if not active:
                raise RuntimeError(
                    "stop flag, deadline or insufficient remaining budget"
                )
            done, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in done:
                cost, held, n = future.result()
                exposure += cost + held
                print(
                    time.ctime(),
                    name,
                    active.pop(future),
                    cost,
                    held,
                    n,
                    exposure,
                    flush=True,
                )
    return exposure


def main():
    global c, dispatch, series, arm, blind, research, model_calls, Store
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--prepare", action="store_true")
    actions.add_argument("--run", action="store_true")
    actions.add_argument("--worker", nargs=4, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("assertions required")
    os.umask(0o077)
    os.chdir(RUNNER)
    sys.path.insert(0, str(RUNNER))
    import arm
    import blind
    import config as c
    import dispatch
    import series

    from lab import model_calls, research
    from lab.store import Store

    if not args.worker:
        lock = (ROOT / "resume.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    manifest = ROOT / "resume.json"
    if args.prepare and not manifest.exists():
        docs = schedule()
        assert (ROOT / "HALT_HOSTED").exists() and not (ROOT / "STOP").exists()
        c.save(
            manifest,
            {
                "freeze": FREEZE,
                "code": c.digest(HERE.read_bytes()),
                "created": time.time(),
                "deadline": int(time.time()) + 36000,
                "previous_deadline": c.deadline,
                "policy": "Retain full timeout holds separately, keep terminal failures, no redispatch. TCP keepalive. Original spending and stage validity limits.",
            },
        )
    if manifest.exists():
        am = c.read(manifest)
        assert am["freeze"] == FREEZE and am["code"] == c.digest(HERE.read_bytes())
        c.deadline = am["deadline"]
    if args.worker:
        assert manifest.exists()
        name, ident, until, restart = args.worker
        return worker(name, ident, float(until), bool(int(restart)))
    docs = schedule()
    todo = {name: [] for name in STAGES}
    spent = held = ops = 0
    for name, doc in docs.items():
        for item in doc["schedule"]:
            result = inspect_case(ROOT / name, item, args.prepare or args.run)
            if result is None:
                todo[name].append(item)
            else:
                cost, h, n = result
                spent += cost
                held += h
                ops += n
    exposure = spent + held
    print(
        "Series excluding controls",
        spent,
        held,
        ops,
        "remaining",
        {k: len(v) for k, v in todo.items()},
        flush=True,
    )
    assert exposure <= c.total and not todo["pilot"] and not todo["initial"]
    assert series.check("initial") == c.read(ROOT / "initial/audit.json")
    if not args.run:
        return
    assert manifest.exists() and not (ROOT / "STOP").exists()
    archived = ROOT / "HALT_HOSTED.original"
    if not archived.exists():
        (ROOT / "HALT_HOSTED").rename(archived)
    dispatch.gate()
    for name in STAGES[1:]:
        if todo[name]:
            exposure = run_stage(name, docs[name], todo[name], exposure)
        audit = series.check(name)
        values = [inspect_case(ROOT / name, i) for i in docs[name]["schedule"]]
        assert sum(v[0] for v in values) == audit["cost"]
        if name != "initial":
            audit.update(
                held_nusd=sum(v[1] for v in values),
                amendment=c.digest(manifest.read_bytes()),
            )
            c.save(ROOT / name / "audit.json", audit)
        print(name, audit, flush=True)
        if not audit["passed"]:
            raise RuntimeError("stage failed validity gate")
    c.save(ROOT / "series-end.json", {"exposure_nusd": exposure, "ended": time.time()})


if __name__ == "__main__":
    main()
