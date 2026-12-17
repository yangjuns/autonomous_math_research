"""Compare two frozen, local research_tracks.py trees using fresh processes."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory


def compare(before, after, output, workers=6, pairs=5):
    trees = {"before": before.resolve(), "after": after.resolve()}
    if output.exists() or not 1 <= workers <= 32 or pairs < 1:
        raise ValueError("use a fresh output file, 1 to 32 workers and at least one pair")
    scripts = [(tree / "research_tracks.py").read_bytes() for tree in trees.values()]
    if scripts[0] != scripts[1]:
        raise ValueError("use the same driver, inputs and checks for both snapshots")
    env = dict(os.environ, PYTHONHASHSEED="0")
    env.pop("PYTHONPATH", None)
    runs = []
    expected = None
    with TemporaryDirectory(dir=output.parent) as temp:
        for i in range(pairs):
            order = ("after", "before") if i % 2 else ("before", "after")
            for tag in order:
                dest = Path(temp).resolve() / f"{tag}-{i}.json"
                # Ignore any copied bytecode. Include startup, worker shutdown and I/O.
                command = [
                    sys.executable, "-B", "-X", f"pycache_prefix={dest.parent / 'empty'}",
                    "research_tracks.py", "--workers", str(workers), "--output", str(dest),
                ]
                start = time.perf_counter()
                subprocess.run(command, cwd=trees[tag], check=True, env=env)
                wall = time.perf_counter() - start
                data = json.loads(dest.read_bytes())
                required = {"width", "circuits", "three_sat"}
                if data["workers"] != workers or not required <= data["results"].keys():
                    raise ValueError("worker count or required tracks changed")
                result = json.dumps(data["results"], sort_keys=True, allow_nan=False)
                if expected is None:
                    expected = result
                elif result != expected:
                    raise ValueError(f"result mismatch in pair {i+1}, {tag}")
                runs.append(dict(pair=i + 1, version=tag, wall=wall, compute=data["seconds"]))
    summary = {}
    for field in ("wall", "compute"):
        times = {
            tag: median(r[field] for r in runs if r["version"] == tag) for tag in trees
        }
        ratio = times["before"] / times["after"]
        summary[field] = dict(
            median_seconds=times, speedup=ratio, saved_percent=100 * (1 - 1 / ratio)
        )
    report = dict(
        workers=workers, pairs=pairs, python=sys.version, runs=runs, summary=summary,
        driver_sha256=hashlib.sha256(scripts[0]).hexdigest(),
        results_sha256=hashlib.sha256(expected.encode()).hexdigest(),
        results=json.loads(expected),
    )
    with output.open("x") as f:
        json.dump(report, f, indent=2)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("before", "after", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--pairs", type=int, default=5)
    print(json.dumps(compare(**vars(parser.parse_args())), indent=2))
