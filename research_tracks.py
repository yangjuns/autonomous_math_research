"""Replay local P vs NP investigations concurrently, without API calls."""

import argparse
import json
import multiprocessing
import os
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from tests import test_width_consistency as width
from tools import director_checks, pipeline_replay, vm_replay
from tools import branch_replay, clique_walk_trial, cycle_cut_trial, linear_matching_trial, subset_moduli_trial
from tools import growth_samples, paper_checks, resident_evidence, tail_cost
from tools import check_proof_front, check_preview, check_sparse_witness, check_unary_audit, sat_repair_check
from tools import circuit_search, parity_prequeries, projection_orders, resolution_grid, three_sat
from tools.branch_experiments import EXPERIMENTS
from tools.connected_parity import check as check_connected_parity
from tools.new_directions import algebra, isolation, matching, projection
from tools.proposal_lower import communication
from tools.strategy_proposal import strategy


def branch_checks():
    return {**branch_replay.check(), "vm_switches": vm_replay.check()}


def parity_checks():
    return {**strategy(), "isolation": isolation(),
            "connected_parity": [check_connected_parity(m) for m in (2, 3, 4)]}


def projection_checks():
    return {**projection(), "order_gadget": projection_orders.check(),
            "encoding_round_trips": paper_checks.encoding(),
            "short_record_witnesses": resident_evidence.check(),
            "parallel_replay": pipeline_replay.check(),
            "three_state_routes": director_checks.three_state()}


def resolution_checks():
    return {**EXPERIMENTS["resolution"](), "split_grid": resolution_grid.check()}


def matching_checks():
    return {**matching(), "linear": linear_matching_trial.check(),
            "cyclic": paper_checks.matching()}


def cycle_checks():
    return {**EXPERIMENTS["cycle"](), "cut_counts": cycle_cut_trial.trial()}


def clique_checks():
    return {**EXPERIMENTS["clique"](), "walks": clique_walk_trial.check()}


def subset_checks():
    return {**EXPERIMENTS["subset"](), "groups": subset_moduli_trial.experiment(),
            "dense": paper_checks.partition(), "restrictions": paper_checks.restrictions()}


def unary_checks():
    return {**check_unary_audit.check(), "sparse": check_sparse_witness.check(),
            "preview": check_preview.check()}


CHECKS = {
    "proof-front": check_proof_front.check,
    "unary-diagonal": unary_checks,
    "direct-sat": sat_repair_check.check,
    "tensor-support": director_checks.tensor_support,
    "boundary-rank": director_checks.boundary_rank,
    "marginals": director_checks.marginals,
    "archived-cuts": director_checks.archived_cuts,
    "branch-replay": branch_checks,
    "tail-cost": tail_cost.check,
    "growth-samples": growth_samples.check,
    "communication": communication,
    **EXPERIMENTS,
    "resolution": resolution_checks,
    "projection": projection_checks,
    "matching": matching_checks,
    "clique": clique_checks,
    "cycle": cycle_checks,
    "subset": subset_checks,
    "algebra": algebra,
    "strategy": parity_checks,
}


def run(workers, *, original_only=False, mp_context=None):
    if mp_context is not None and mp_context.get_start_method() == "fork":
        # Build the width index once. Workers inherit it copy-on-write and
        # still check every shard independently, without caching results.
        width.extension.template_bound()
    with ProcessPoolExecutor(workers, mp_context=mp_context) as pool:
        # The two communication experiments share no inputs computed at run time.
        queries = None if original_only else pool.submit(parity_prequeries.check)
        circuits = [pool.submit(circuit_search.experiment, x) for x in (False, True)]
        chains = [pool.submit(three_sat.experiment, n) for n in (12, 10, 8, 6, 4)]
        local = pool.submit(width.tight_patterns)
        compatible = pool.submit(width.compatible)
        extra = {} if original_only else {
            name: pool.submit(check) for name, check in CHECKS.items()
        }
        rows = width.projection_rows()
        # Overpartition to distribute expensive projection extensions.
        chunks = min(24, len(rows))
        shards = [rows[i::chunks] for i in range(chunks)]
        special = sum(pool.map(width.check_shard, shards))
        patterns, (guards, tight) = local.result(), compatible.result()
        if (patterns, guards, tight, len(rows), special) != (8, 24, 20, 469, 1):
            raise AssertionError("width certificate changed")
        limited, general = [job.result() for job in circuits]
        if not all(
            a >= b for a, b in zip(limited["costs"], general["costs"], strict=True)
        ):
            raise AssertionError("more gates cannot increase minimum cost")
        samples = [job.result() for job in chains]
        for row in samples:
            if not row["control"]["sat"] or any(
                row[key]["sat"] for key in ("plain", "memo", "distinct")
            ):
                raise AssertionError("wrong SAT decision")
        results = {name: task.result() for name, task in extra.items()}
        if queries is not None:
            results["communication"]["parity_queries"] = queries.result()
        return {
            "width": {
                "patterns": patterns,
                "guards": guards,
                "tight": tight,
                "projections": len(rows),
                "parity_cases": special,
            },
            "three_sat": samples,
            "circuits": [limited, general],
            **results,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workers", type=int, default=min(6, os.process_cpu_count() or 1)
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--original-only", action="store_true",
                        help="Run just the three original tracks for like-for-like timing")
    parser.add_argument("--recheck-truncated", action="store_true",
                        help="Reconstruct the second cloud sample locally and retry capped graphs")
    parser.add_argument("--vm-samples", action="store_true",
                        help="Independently check five representative VM examples")
    parser.add_argument("--overlap-audit", type=Path, metavar="RESULT",
                        help="Verify the four-arc mask experiment using a generating function")
    args = parser.parse_args()
    if args.workers < 1 or args.workers > 32 or args.output.exists():
        parser.error("use 1 to 32 workers and a fresh output file")
    start = time.monotonic()
    # Only opt into fork for the single-threaded Linux command-line tool.
    context = None
    if sys.platform == "linux" and threading.active_count() == 1:
        context = multiprocessing.get_context("fork")
    if args.overlap_audit:
        if args.original_only or args.recheck_truncated or args.vm_samples:
            parser.error("choose one replay mode")
        from tools.overlap_audit import check
        result = {"overlap": check(json.loads(args.overlap_audit.read_bytes()))}
    elif args.vm_samples:
        if args.original_only or args.recheck_truncated:
            parser.error("choose one replay mode")
        from tools.diverse_checks import check
        result = {"vm-samples": check()}
    elif args.recheck_truncated:
        if args.original_only:
            parser.error("choose the original tracks or the cloud archive replay")
        from tools.recheck_truncated import check
        result = {"archived-cuts": check(args.workers)}
    else:
        result = run(args.workers, original_only=args.original_only, mp_context=context)
    seconds = time.monotonic() - start
    with args.output.open("x") as out:
        json.dump(
            {"completed": time.time(), "workers": args.workers, "seconds": seconds, "results": result},
            out,
            indent=2,
        )
    print(f"{len(result)} tracks with {args.workers} workers in {seconds:.3f} seconds")
