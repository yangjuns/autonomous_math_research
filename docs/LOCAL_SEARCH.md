# Local parallel search

Use [local_search.py](../local_search.py) for two-clause SAT extensions or
small propositional Lean goals. Each job runs independently. The tool
needs the project's Lean distribution and the local verification sandbox.
It makes no model calls and writes no campaign grades. Jobs that need a
different mathematical approach still belong in a research campaign.

## Run a batch

Use the following input format. Results preserve input order. Choose a new
output filename each time.

```sh
mkdir -p .lab/quick
cat > .lab/quick/jobs.json <<'JSON'
[
  {"core": [[1,2,3,-4],[-1,-2,-3,4]], "width": 4},
  {"lean": "∀ A B C : Prop, (A → B) → (B → C) → A → C"}
]
JSON
python3 local_search.py .lab/quick/jobs.json --workers 4 --output .lab/quick/results.json
```

**SAT.** Supply two distinct signed clauses, each of length at least three.
The width limit is 3 to 6. The optional `variables` limit defaults to 13
and bounds the variable IDs. The [C search](../tools/extension.c) keeps
both clauses and allows zero, one or two additional clauses. It maximizes
the ratio of fixed cost b to adaptive height h within these limits. Output
includes the formula, a cover, a decision tree and an exact rational score.
The Python minimax and covering solvers recompute the winning costs. When
b exceeds h, direct replay checks the tree at height h and rules out fixed
sets through size b−1. This certifies the example. Exhaustiveness of the
search relies on the argument below and the implementation.

**Lean.** Supply a proposition with a universal block of single-letter
propositional variables. The [term generator](../tools/logic_search.py)
handles implication, conjunction and disjunction using constructive
rules, bounded case splits and a size limit. Each returned proof term
passes the existing Lean and axiom check on the input proposition.
Unsupported or unsuccessful searches return `unresolved`. Independent
review of the translation from ordinary language is still required for
formal acceptance. An unresolved result says nothing about falsity.

## How the SAT search avoids repeated work

1. Flip variables so their first occurrence is positive and group them by
   their signed incidence in the core. A permutation inside any group
   preserves the core. Enumerate the four membership choices for the two
   new clauses in sorted order inside each group. Order the new clauses
   by decreasing size. New clauses of width at most two never affect either
   cost. Try all signs on existing variables and normalize each fresh
   variable's first sign. Undo the flips and permutation for output.
2. A fixed solution must hit every triple of variables in each wide clause.
   Branch on a triple in a clause that shares variables with others.
   Variables private to this clause are interchangeable. With disjoint
   supports the costs add. A variable in all active clauses can replace
   any pick in an optimal solution. With two clauses of demands r and s
   and overlap k, sharing up to min(r,s,k) picks gives the exact cost
   max(r,s,r+s−k). Compute the fixed cost once per support pattern.
3. For adaptive height it suffices to try a fixed solution or a query
   occurring with both signs in wide clauses. A single-polarity query can
   be delayed by following its falsifying branch and appending the query
   at each leaf. Its satisfying answer only deletes additional clauses.
   Delay any initial sequence of such queries until the first mixed query,
   or obtain a fixed solution if no mixed query occurs. Each mixed query
   removes at least one wide clause on both branches. For two clauses with
   opposite signs on a variable, querying it leaves at most one clause, so
   the largest individual demand is achievable.
4. Height is at least the original core height and at least the widest
   clause length minus two, since an adversary can falsify that clause's
   queried literals. Prune patterns unable to beat the current ratio even
   at this lower bound. Use integer cross products throughout.

## Where hosted time went

At the 20:07 Pacific interruption on 15 December, 336 scored arms had
grades. Provider calls consumed 91.91% of aggregate worker time and
planning alone consumed 44.2%. The ablation occupied 7.82 of 8 slots on
average during active windows. HTTP 402 stopped dispatch despite local
budget headroom. These observations include parallel workers and exclude
time spent paused. The [live report](../.lab/night/EFFICIENCY.md) changes
as additional arms finish.

Among those 336 arms, 159 SAT campaigns reached a final director summary.
Removing that turn preserved the best signed-core score in all 159 cases.
One ending supplied a new formula. The 161 requests including retries used
2,151.05 aggregate worker seconds and $10.4143 at the recorded rates.
This is a retrospective estimate of avoidable work. A new task could
benefit from one more example. Use [`--local-close`](RESEARCH.md#configure-recovery-and-local-sat-search)
on new SAT plans when that tradeoff is appropriate. Same-plan measurement
reuse also reduces repeated SAT work without transferring evidence across
arms. The active Step 4 protocol retains its frozen code and call order.

## Offline results on completed cases

Each pair supplied one job from the two arms' common objective. The solver
received just the core and width, or the Lean proposition. We compared
scores after solving. All examples were already exposed. These runs do
not measure blind generalization, semantic review or end-to-end campaign
throughput, and they did not alter the frozen comparison.

| Stage | SAT jobs | Better than both arms | Tied the better arm | Target inequalities refuted | Lean terms checked |
|---|---:|---:|---:|---:|---:|
| Initial | 20 | 7 | 13 | 9/10 | 1/10 |
| Extended | 60 | 32 | 28 | 28/30 | 40/40 |
| Ablation | 30 | 14 | 16 | 15/15 | 20/20 |

All 110 SAT examples achieved b/h above one. Three of 55 target
inequalities survived this restricted search. This does not prove them.
Nine initial Lean goals were outside the searcher's capabilities.
The local [summary](../.lab/accel/optimized/summary.json) contains per-pair
comparisons. The [extended input](../.lab/accel/tasks.json) and
[output](../.lab/accel/optimized/result-4.json) reproduce the largest batch.

### Concurrency measurement

The 100 extended jobs ran three times per setting on a six-CPU host
while the live campaign was running. Timings include compilation, SAT
replay and local Lean checks. All nine result arrays matched exactly.

| Local workers | Elapsed seconds | Median seconds |
|---:|---|---:|
| 1 | 11.58, 12.52, 14.90 | 12.52 |
| 4 | 4.42, 4.71, 5.95 | 4.71 |
| 6 | 5.27, 5.15, 6.67 | 5.27 |

The default uses up to four workers, which gave a 2.66× median speedup
over one in this sample. A different mix of tasks or competing work may
change the best setting. Rerun the batch with `--workers` to compare.

## Width-five proof checks on 15 December 2026

The [final campaign report](../.lab/night/EFFICIENCY.md) attributes
91.81% of aggregate scored worker time to hosted requests. A later
Astra request returned HTTP 429. The following local work has no
dependency on the hosted queue. The timings measure individual checks,
not the rate of mathematical discovery or a forecast for P versus NP.

The [depth-seven calculation](DEPTH_SEVEN.md) has 67 independent prefix
classes. The original implementation repeated the continuation search
for each fallback case. Caching by answers and canonical labels cuts
17,864,806 fifth-label trials to 6,368,782. A worker handles each prefix
whose ordinal modulo the number of workers equals its own zero-based
index. The [test harness](../tests/test_depth_seven.py) checks each
shard's size and the combined counts. Any uncovered case fails the run.

| Depth-seven verifier | Median of three runs, seconds |
|---|---:|
| Original uncached, one worker | 2.6290 |
| Cached, one worker | 1.0621 |
| Cached, four workers | 0.3677 |
| Cached, six workers | 0.3213 |

[Local timings](../.lab/speed/times) include process startup and exclude
compilation and the matching example. The matching example now exploits
the disjoint private triples, testing all eight shared subsets for fixed
cost and four guard paths for adaptive height. This avoids expanding a
large minimax tree to rediscover the same disjoint residual instances.

The [new packing bound](WIDTH_PACKING2.md) uses bitsets to update the
degrees of many neighbors at once. The packing extension test took 5.13
seconds compared with 11.34 seconds in the original implementation.
Replay on 3,197 inputs preserved scores and the sequence of 282,054
pair and triple selections. The [new upper bound](WIDTH_ROUNDING2.md)
has a separate 71-interval rational check. All can be checked locally.

    python3 -m unittest -v tests.test_depth_six tests.test_depth_seven
    python3 -m unittest -v tests.test_width_packing tests.test_width_packing2
    python3 -m unittest -v tests.test_width_rounding tests.test_width_rounding2
