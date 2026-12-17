"""Offline search for small SAT extensions and constructive Lean terms."""

import argparse
import json
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path

from lab import formal, replay, research_sat, sat
from lab.isolate import LEAN
from lab.providers import integer
from tools import logic_search

HERE = Path(__file__).resolve().parent


def compile_solver(folder):
    binary = Path(folder).resolve() / "extension"
    subprocess.run(
        [
            LEAN / "bin/leanc",
            "-O3",
            "-Wall",
            "-Wextra",
            HERE / "tools/extension.c",
            "-o",
            binary,
        ],
        check=True,
    )
    return binary


def extension(binary, core, width, variables=13):
    """Optimize the ratio, then independently check the winning instance."""
    integer(width, 3, 6)
    integer(variables, 3, 13)
    research_sat.validate_formula(core, width, variables, 2)
    if len(sat.canonical(core)) != 2 or min(map(len, core)) < 3:
        raise ValueError("expected two distinct clauses of width at least three")
    a, b = map(set, core)

    def column(i):
        # Normalize the first occurrence of each variable to positive.
        x = -i if -i in a or (i not in a and -i in b) else i
        return (x in a, x in b or -x in b, -x in b), x

    types, names = zip(*sorted(column(i) for i in range(1, variables + 1)))
    masks = [sum(flag << i for i, flag in enumerate(bits)) for bits in zip(*types)]
    process = subprocess.run(
        [binary],
        input=" ".join(map(str, [width, variables, *masks])),
        text=True,
        capture_output=True,
        check=True,
        timeout=120,
    )
    fixed, height, x, sx, y, sy, supports, trials = map(int, process.stdout.split())
    clauses = list(core)
    for mask, neg in [(x, sx), (y, sy)]:
        if mask:
            clauses.append(
                [
                    -v if neg & (1 << i) else v
                    for i, v in enumerate(names)
                    if mask & (1 << i)
                ]
            )
    research_sat.validate_formula(clauses, width, variables, 4)
    h, tree = sat.adaptive(clauses)
    cover = sat.coverage(clauses)
    if (len(cover), h) != (fixed, height):
        raise RuntimeError("C and Python solvers disagree")
    if h < fixed:
        replay.check(clauses, tree, h)
        if fixed - 1 > h:
            replay.check(clauses, tree, fixed - 1)
    elif len(sat.fixed(clauses)) != fixed:
        raise RuntimeError("fixed-set solvers disagree")
    return dict(
        clauses=clauses,
        b=fixed,
        h=h,
        score=str(Fraction(fixed, h)),
        tree=tree,
        cover=cover,
        supports=supports,
        trials=trials,
    )


def solve(task, binary):
    if "core" in task:
        return extension(binary, task["core"], task["width"], task.get("variables", 13))
    lean = task["lean"]
    term = logic_search.search(lean)
    if term is None:
        return dict(lean=lean, term=None, status="unresolved")
    check = formal.verify(lean, term)
    return dict(
        lean=lean,
        term=term,
        status="Lean checked, meaning unreviewed",
        log=check["log"],
        checker=check["checker"],
    )


def batch(tasks, workers):
    integer(workers, 1, 32)
    if not isinstance(tasks, list) or not all(isinstance(t, dict) for t in tasks):
        raise ValueError("expected a JSON list of tasks")
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(workers) as pool:
        binary = compile_solver(folder) if any("core" in t for t in tasks) else None
        return list(pool.map(lambda task: solve(task, binary), tasks))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tasks", type=Path, help="JSON array of {core,width} or {lean}")
    parser.add_argument(
        "--workers", type=int, default=min(4, os.process_cpu_count() or 1)
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("choose an unused output path")
    start = time.monotonic()
    results = batch(json.loads(args.tasks.read_bytes()), args.workers)
    seconds = time.monotonic() - start
    with args.output.open("x") as stream:
        json.dump(
            dict(workers=args.workers, seconds=seconds, results=results),
            stream,
            ensure_ascii=False,
            indent=2,
        )
    print(
        f"{len(results)} tasks in {seconds:.2f}s, "
        f"{sum('b' in r and r['b'] > r['h'] for r in results)} SAT gaps, "
        f"{sum(bool(r.get('term')) for r in results)} Lean terms checked"
    )


if __name__ == "__main__":
    main()
