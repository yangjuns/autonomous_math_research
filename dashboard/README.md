# Local research dashboard

Open [the dashboard](http://127.0.0.1:8765/) with the WSL user service
`math-research-monitor.service` running. On a machine without the service,
run `python3 monitor.py` from the repository root. It requires the private
Step 4 schedules, outcomes and review ledger under `.lab/night`.

Keep the server on loopback. The home page shows the reviewed P vs NP
status and estimates from `monitor.proof_snapshot`. Record reviewed progress,
the evidence cutoff, spending and the finding in `dashboard/proof.json`.
Spending and elapsed time cannot earn proof credit.

## Language and workflow samples

Choose **English** or **中文** in the header on any dashboard page. The
choice applies to all seven pages, survives reloads and syncs across tabs
in the same browser profile. Chinese is the default on a first visit.

Select a [workflow node](http://127.0.0.1:8765/architecture#research-flow)
to inspect up to three actual questions and any available conclusions.
Sample text stays in its original language. New automated research requests
and replies use English regardless of the display language.

## Theorem and hypothesis graph

Open the [interactive graph](http://127.0.0.1:8765/graph) to trace an implication or inspect a Lean declaration. See the [graph guide](../docs/THEOREM_GRAPH.md) for evidence types, sources, API queries and index maintenance.

## Read-only proof status

The score measures reviewed coverage of a single proof of P = NP or P ≠ NP.
It cannot measure the probability of success or the fraction of intellectual
effort already spent. Until there is a sufficient argument with explicit
proof obligations, `proof_plans` and `verified` are empty and the score is zero.

Before awarding credit, the research reviewers register an argument under
a stable ID in `proof_plans`. Map its necessary statements to positive integer
weights totaling 100, including a `conclusion` weight for the full implication.
Freeze that allocation. A changed argument gets a new ID. At each review,
append the cutoff, settled project costs in nanodollars, finding and the full
set of still-valid evidence in `verified`, keyed by argument ID then statement
ID. Each value references the corresponding review. Reviewers check the
mathematics. The dashboard checks the allocation, sums the supported weights
and takes the highest single total. Omitting retracted evidence removes its
credit. A conclusion requires all the supporting statements in that argument.

The speedometer distinguishes a missing proof plan from a registered plan
with no currently supported steps. Read the [workflow](http://127.0.0.1:8765/architecture) for current hypotheses and the [results](http://127.0.0.1:8765/results) for independently checked outputs. Send new requests directly in the project chat. The local inbox and agent ratings are archived offline.

The observation window starts at the first recorded API settlement in the
semantic review ledger. Reviews freeze confirmed proof points, time and
project API spending excluding holds. The first three figures show reviewed proof
progress, days per percentage point and API dollars per percentage point.
With positive net credit, divide elapsed days and settled spending by the
reviewed points. At zero credit, including after retraction, the measured
pace and speed score remain zero. For planning only, model point arrivals
as a constant-rate Poisson process with Jeffreys prior. With zero arrivals
over T days the posterior mean rate is 0.5/T. Its reciprocal gives a
plug-in estimate of 2T days per point. Holding the daily spend fixed gives
twice the cutoff spending per point. This is a highly uncertain heuristic.
Proof steps may be dependent and uneven, completion is not assured, and
the posterior mean waiting time itself is infinite in the zero-count case.
Multiply unrounded unit estimates by outstanding points before rounding
for display. The target date plays no part in either calculation.

Initial HTML, `/api/proof` and `/api/status` use the same forecast.
The numeric fields `days_per_point`, `usd_per_point`, `remaining_days` and
`remaining_usd` agree between `proof` and `proof.forecast`. The source
appears in `proof.estimate_basis` and `proof.forecast.basis` as `model` at
zero credit and `observed` otherwise. Live ledger updates do not move the review
cutoff. Only `proof.target` reports the deadline and required pace, computed
as calendar days left at review divided by remaining percentage points.
The required pace is null when the deadline has arrived or the proof is complete.

The [speedometer](http://127.0.0.1:8765/#speedometer) and its numeric
readouts use a single score, `proof.speed_score`. It equals 60 times the
reviewed daily rate divided by 100/182. A score of 60 corresponds to one
reviewed point every 1.82 days. Only the needle stops at 120. Both numeric
readouts show the full score. Completing tasks cannot change this score.

While the home tab is visible, it checks `/api/proof` once a second.
This endpoint reads the review record independently of the five-second
ledger refresh. The last check time and the review cutoff are distinct.
A failed check keeps the last reading visible and flags it until recovery.

[Institute results](http://127.0.0.1:8765/results) is a dated editorial
summary. Update the interval graphic, text and evidence links together
when a new written bound is reviewed. The navigation test compares the
displayed fractions to the research notes.

### Paper impact estimates

For every public paper, keep one `article.publication` with the release,
review status, theorem, evidence links and an `.impact-rating` in
`results.html`. Keep the articles in descending order of estimated impact.
When adding or rescoring a paper, update the index links in the same order
with matching titles and totals. Evaluate candidates before recommending separate papers.
Do not count drafts, experiments, revisions or individual lemmas as extra
publications. Use the same four 0–25 judgments across papers and add them
once. A proof of the Riemann hypothesis anchors 100. Scores are editorial
estimates of potential value. A score of 15 does not imply 15% of that
proof's value. Keep these estimates separate from proof progress.

| Dimension | Limited evidence (1–5) | Substantial (10–15) | Exceptional (20–25) |
| --- | --- | --- | --- |
| 问题重要性 | A narrow parameter case | A recognized problem in a subfield | A central problem across fields |
| 新增贡献 | A local improvement over a simple baseline | A documented advance on the closest comparable work | A major open problem resolved |
| 技术深度 | A short adaptation | A new argument overcoming a known obstacle | A fundamentally new technique |
| 可复用性 | A test case or specialized lemma | A method with several demonstrated uses | Broad consequences across fields |

Use 0 for no demonstrated contribution on an axis. Interpolate between
anchors and explain the evidence and limits. Compare like assumptions and
avoid claiming priority from a limited search. Check Lean coverage separately.
Reassess when a theorem changes, a prior result is found or independent use
is documented. Below 30, favor a technical note or a combined paper. At 30
or above, review the case for a standalone submission. This guideline never
authorizes publication. Check the breakdown and layout with
`uv run --offline --with playwright python tools/check_dashboard.py /results`.

[Research materials](http://127.0.0.1:8765/research) contains the guide,
local results, benchmark statistics and archive. Old guide and experiment
bookmarks redirect there. The live ledger and research data refresh every
five seconds independently of the proof assessment.

## Budget decisions

The home page shows cumulative API spending separately above the proof snapshot.
It uses `finances.spent` for the project and shows `finances.held` separately.
The [ledger](http://127.0.0.1:8765/#ledger) breaks down recorded usage by
Step 4, earlier experiments, Astra and dashboard trials. The top-level
`spent` field covers Step 4 alone.

Budget decisions appear in the spending section on the
[proof home page](http://127.0.0.1:8765/#budget) only while a proposal is
pending. API and cloud requests close independently on approval or rejection.
With no outstanding decisions the entire section disappears, including after
reload. The dashboard feed at `/api/status` returns `null` for each of
`request` and `cloud` unless that proposal is pending. This also clears cards
in older open tabs at their next sync. Past experiments are collapsed under
[research history](http://127.0.0.1:8765/research#cloud-report). The ledger shows cloud
estimates separately from API charges. The progress link and browser tab show a pending indicator until
the decision or expiry. Home and research reuse the status feed. Other
pages read only the pending flag from `/api/budget-status` every five seconds.

Generate a pending proposal with `python3 funding.py prepare`. This makes
no API calls. The dashboard shows the estimated cost, hard cap and destination.
The single 通过并启动 action records consent and starts that frozen trial immediately.
拒绝 closes the proposal without dispatch. Requests with the old two-step
protocol fail closed. The decision lock and the worker's starting-state check
prevent a repeated click from launching a second trial. A plan expires after
seven days and is invalidated by changes to the controller or witness checkers.

The small trial sends four questions with two frozen notes per request.
It has an $18.88 cap covering four $4.718592 reservations. Settlements
replace reservations. The scope applies only to this trial. Each operation
maps back to its question via `dispatch.json`. The local checker tests
candidate formulas, gate lists and compatible centers as data. It does not
run returned code or certify the accompanying prose. Results and receipts
stay in `.lab/funding/`. No second user action is needed.

The separate `python3 funding.py prepare-scale` proposal freezes 100 distinct
finite construction tasks in six families with a $471.86 cap. Review the local
controls first. The VM uses a [separate approval](../docs/CLOUD_TRIAL.md).
For the 15 December batch, replay the frozen receipts and compare both sets
of controls without external calls using
`python3 tools/audit_scale_run.py 3358b46ad904506e45d092432f26e33fad36f30b7c57b73cabe5dd531c6691f4`.
The dated table on [the research page](http://127.0.0.1:8765/research#cloud-report)
records that replay.

## Model API traffic

[API 调用监控](http://127.0.0.1:8765/calls) polls the read-only
`/api/calls?hours=1` endpoint every three seconds while visible. Choose a
1, 6 or 24 hour window, select a model, or filter the request table by status,
model name or short ID. The chart counts overlapping request intervals, so it
can show calls that both started and ended between polls. Times use Los Angeles
local time. A failed refresh freezes the last snapshot and displays a warning.

`tools/call_status.py` reads the project's model call ledgers, including
individual and parallel runs and approved batches beyond the current pointer.
Models are discovered from dispatch history. Live requests need an open
operation and an unexpired matching lease. For instrumented streams, a send or
response event is also required. Older clients only establish ledger activity
and are labeled accordingly. The display distinguishes outstanding billing
from activity and keeps terminal times stable across late reconciliation.
It excludes agent presence, queued work and traffic outside these ledgers.
The endpoint returns opaque IDs and timing metadata without prompts or replies.

Run `python3 -m unittest tests.test_dashboard_calls tests.test_dashboard_streams`
and `uv run --offline --with playwright python tools/check_calls.py` for offline
checks with temporary ledgers and browser fixtures.

## Research workflow

[Research workflow](http://127.0.0.1:8765/architecture) shows the hypothesis pool and external sources. OpenGoat metadata comes from the existing local SQLite index. Its timestamp indicates when the index changed. Neither indexing nor a source link establishes independent verification.

## Efficiency benchmarks

The first three paired runs used six workers and alternating order. Old times
were 5.118, 5.711 and 5.077 seconds. New times were 2.904, 4.142 and 3.449
seconds. The complete results matched. Run
`python3 research_tracks.py --workers 6 --output .lab/check-efficiency.json`
with an unused output filename for a fresh measurement. For the original
and optimized circuit and SAT comparisons run
`python3 -m unittest tests.test_circuit_efficiency tests.test_sat_efficiency`.
The local baseline snapshot and paired data are in the ignored
`.lab/efficiency/` directory.
