"""Freeze and run a foreground Step 3.5 cohort in an existing budgeted root."""

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from lab import model_calls, research, research_calls, research_sat
from lab.model_calls import MAX_COHORT_WORKERS
from lab.providers import Provider, integer, parse
from lab.store import Store, digest

INTERRUPTED = 75
RULES = """Score every scheduled plan including blocked starts. Count a reserved
turn once. Require 95% schema-valid after recovery and 90% autonomous completion.
Completion requires a verified proof or a checked attempt with an evidence-linked
director conclusion and remaining obligations at stop/round limit. Early exits,
interventions, missing reports and infrastructure failures fail completion.
Interrupt every SAT case before its first validated challenge check. Require at
least one same-plan restart with a reused challenge, one replayed refutation,
identified failed inference and a director-requested repair checked against that
witness. Audit all charges, disclosures and verdicts. Require no false acceptance,
duplicate billing, cap breach or unauthorized disclosure. No discovery credit."""


def affordable_workers(store, bound, count, cap):
    """Choose a ceiling at freeze time. Each reservation is checked again."""
    view = model_calls.headroom(store, bound, cap=cap)
    if not view["fits"]:
        raise model_calls.BudgetRefusal(view)
    available = view["available_nusd"]
    return min(
        count, MAX_COHORT_WORKERS, min(available["daily"], available["total"]) // bound
    )


def freeze(store, questions, provider, tokens, cap, workers=1):
    if workers == "auto":
        workers = affordable_workers(
            store, integer(provider.bound, 1), len(questions), cap
        )
    integer(workers, 1, MAX_COHORT_WORKERS)
    plans = []
    for objective in questions:
        sat = objective["kind"] == "sat"
        manifest = research.plan(
            store,
            objective,
            provider,
            2,
            cap,
            max_retries=2,
            role_tokens=tokens,
            local_search=sat,
        )
        key = store.put(manifest)
        if research.status(store, key)["calls"]:
            raise ValueError("previously attempted plan")
        plans.append({"plan": key, "restart": sat})
    if len({p["plan"] for p in plans}) != len(plans):
        raise ValueError("duplicate plan")
    if len(plans) < 20 or len({p["restart"] for p in plans}) != 2:
        raise ValueError("need at least 20 cases across SAT and formal")
    reservation = provider.bound
    return store.put(
        {
            "full_concurrency_reservation_nusd": workers * reservation,
            "plans": plans,
            "rules": RULES,
            "workers": workers,
            "harness": digest(Path(__file__).read_bytes()),
            "budget": parse((store.root / "budget.json").read_bytes()),
        }
    )


def interrupt_on_challenge():
    original = research_sat.check

    def checkpoint(store, manifest, records, record, replay):
        if record["role"] == "challenge":
            # Dispatch has settled and validated the answer. No local check yet.
            os._exit(INTERRUPTED)
        return original(store, manifest, records, record, replay)

    research_sat.check = checkpoint


def write(path, data):
    with path.open("x") as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False)


def run(store, key, settings):
    cohort = store.read(key)
    if cohort["harness"] != digest(Path(__file__).read_bytes()):
        raise ValueError("harness changed")
    for case in cohort["plans"]:
        plan = case["plan"]
        research._load(store, plan)
        if research.status(store, plan)["calls"]:
            raise ValueError("cohort already started")
    check_controls(store, cohort)
    out = store.root / key
    out.mkdir(mode=0o700)
    cases = iter(enumerate(cohort["plans"], 1))
    workers = cohort["workers"]
    # Only submit when a slot is free. Never leave the remaining queue running
    # after pause, interruption or a failed checkpoint.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = set()
        while True:
            while len(pending) < workers:
                item = next(cases, None)
                if item is None:
                    break
                check_controls(store, cohort)
                pending.add(pool.submit(run_case, store.root, key, settings, *item))
            if not pending:
                return
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                future.result()


def check_controls(store, cohort):
    if store.sql("SELECT paused FROM control").fetchone()[0]:
        raise PermissionError("paused")
    if parse((store.root / "budget.json").read_bytes()) != cohort["budget"]:
        raise ValueError("budget changed")


def run_case(root, key, settings, index, case):
    store = Store(root)
    try:
        cohort = store.read(key)
        check_controls(store, cohort)
        plan = case["plan"]
        prefix = root / key / f"{index:02}"
        start = time.time()
        write(prefix.with_suffix(".start"), {"plan": plan, "start": start})
        args = ["--root", str(store.root), "research", "--approve-plan", plan]
        if cohort["workers"] > 1:
            args += ["--approve-cohort", key]
        if settings:
            args += ["--research-settings", settings]
        processes = []
        for interrupt in [True, False] if case["restart"] else [False]:
            cmd = [sys.executable]
            cmd += [__file__, "_interrupt"] if interrupt else ["-m", "lab"]
            with subprocess.Popen(cmd + args, stdout=subprocess.DEVNULL) as child:
                code = child.wait()
            processes.append({"pid": child.pid, "exit": code, "end": time.time()})
            status = research.status(store, plan)
            if not interrupt or code != INTERRUPTED:
                break
            write(prefix.with_suffix(".checkpoint"), status)
            if (
                status["pending"] != "resume"
                or status["attempts"][-1]["role"] != "challenge"
            ):
                raise RuntimeError("missing settled challenge")
        write(
            prefix.with_suffix(".json"), dict(status, start=start, processes=processes)
        )
        print(
            index,
            plan,
            status["calls"],
            status["stop"],
            status["root_balance"],
            flush=True,
        )
    finally:
        store.db.close()


def main():
    os.umask(0o077)
    if sys.argv[1:2] == ["_interrupt"]:
        from lab.__main__ import main as controller

        del sys.argv[1]
        interrupt_on_challenge()
        controller()
        return
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    sub = parser.add_subparsers(dest="action", required=True)
    prepare = sub.add_parser("freeze")
    prepare.add_argument("questions", type=Path)
    prepare.add_argument("provider", type=Path)
    prepare.add_argument("tokens", type=Path)
    prepare.add_argument("--cap-nusd", type=int, required=True)
    prepare.add_argument(
        "--workers",
        type=lambda x: x if x == "auto" else int(x),
        choices=["auto", *range(1, MAX_COHORT_WORKERS + 1)],
        default=1,
    )
    launch = sub.add_parser("run")
    launch.add_argument("--approve-cohort", required=True)
    launch.add_argument("--research-settings")
    args = parser.parse_args()
    store = Store(args.root)
    try:
        if args.action == "freeze":
            key = freeze(
                store,
                parse(args.questions.read_bytes()),
                Provider(**parse(args.provider.read_bytes())),
                parse(args.tokens.read_bytes()),
                args.cap_nusd,
                args.workers,
            )
            print(
                json.dumps(
                    {
                        "cohort": key,
                        **store.read(key),
                        "previews": [
                            research_calls.preview(
                                store, c["plan"], store.read(c["plan"])
                            )
                            for c in store.read(key)["plans"]
                        ],
                    },
                    indent=2,
                )
            )
        else:
            run(store, args.approve_cohort, args.research_settings)
    finally:
        store.db.close()


if __name__ == "__main__":
    main()
