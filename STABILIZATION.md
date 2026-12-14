# Step 3.5 — Autonomous research stabilization

Implementation design · 14 December 2026 · [Implementation checklist](IMPLEMENTATION_PLAN.md#35-autonomous-research-stabilization)

**Goal** — A single approved campaign can recover from a truncated answer, check an objection, revise a claim and survive a controller restart without someone editing prompts, replacing the plan or increasing its budget. A well-supported decision to leave a question open is a legitimate research outcome.

This extends the earlier Step 3.1 restart exercise. It covers foreground SAT and fixed-target Lean campaigns. [RESEARCH.md](RESEARCH.md) describes the current commands. Phases A–D are implemented and tested offline. The [first live cohort](.lab/phase-e/RESULTS.md) stopped early. The [fresh eight-worker cohort](.lab/phase-e-eight/RESULTS.md) passed the proposed gates with 105/106 valid turns and 18/20 autonomous completions under conservative scoring. This document authorizes no dispatch, spending or disclosure.

## What failed in the first campaign

The [private report](.lab/research-01/RESULTS.md) covers one assisted investigation across three plans. Use it for regression tests only. The table contains the baseline even in checkouts without the private logs.

| Observation | Design consequence |
|---|---|
| Three of eight calls failed at their configured output limits. The first proposal used 2,048 tokens, then a challenge and second proposal used 4,096 each. | Truncation is likely. The saved errors lack definitive finish reasons. Require explicit evidence before paying for a retry. |
| A reviewer correctly rejected a flawed argument. The director then cited a ten-variable example with actual b = h = 2. | Keep rejection as a valid research result. Check proposed numerical evidence before a later role relies on it. |
| Three challenger examples missed a false bound. An independent 13-variable follow-up gave b = 5 and h = 3, refuting 2b ≤ 3h. | The eight-variable interface excluded that witness. Add bounded local search and disclose its coverage. Smaller witnesses may exist. |
| Eight calls cost $0.297768. Another full reservation of $4.718592 would have exceeded $5 by $0.016360. | Show affordability before launch and at each turn. The recorded final stop was a failed response. The reservation constrained further recovery. |

The historical restart reproduced a stopped campaign. The [offline restart test](tests/test_research.py) already covers interruption before replay. Neither demonstrates that a live research team can complete a repair across that interruption.

## 1. Separate a research turn from a provider attempt

The original [research controller](lab/research.py) derived the operation ID, call limit and next role from the step sequence. Adding failed retries to that sequence would corrupt round counts and positional lookups for proposals and reviews.

The v2 plan keeps three distinct units. [Request handling](lab/research_calls.py) owns attempt identity and recovery. [SAT evidence handling](lab/research_sat.py) owns candidate order and checkpoints.

| Unit | Identity and persistence |
|---|---|
| Turn | One requested role decision. Key by plan digest and local turn number. Commit one final record in `research_steps`, including a terminal failure if retries are exhausted. Only valid answers advance the workflow. |
| Attempt | One reserved provider operation. Derive its ID from version, plan digest, turn and attempt number. Use the existing `model_calls` ledger and history. Link retries to the previous operation. |
| Round | One validated proposal or repair and its subsequent work. A second attempt at a proposal stays in the same round. |

Persist attempt identity alongside the reservation in the same transaction. Enforce unique operation IDs and unique (plan, turn, attempt) tuples. Store role, request digest, token allowance and parent. Link the settled result, sanitized failure code, finish reason when known, usage, cost and recovery decision. Preserve the existing rule against logging raw provider error bodies, credentials or partial answers. Failed transport attempts never enter mathematical prompts.

Count all reserved attempts toward `max_calls`, including unknown outcomes. Count inherited successful turns toward round state only. Keep prior charges in the shared ledger. Compute remaining logical turns using the existing round ceiling and prefix. Allow at most that many first attempts plus the explicitly approved retry allowance. Default to zero retries. Expose separate counts in `research-status` and the private note. Make `--one` stop after at most one new dispatch even when a retry is eligible.

Keep historical plans and evidence readable. Never reinterpret old operation IDs or silently upgrade an approval. For `--continue-from`, inherit only validated turns with compatible objective, checker and evidence rules. A replacement plan always counts as an intervention.

## 2. Decide recovery from durable evidence

On startup, reconstruct the pending turn from the ledger before considering a new dispatch. Check pause, plan identity, slot, limits and claim versions at the existing boundaries. Keep the controller lock. Never hold a database transaction open across a hosted call or expensive search.

| Observed state, in precedence order | Controller action |
|---|---|
| Turn already committed | Read its next role or terminal outcome. Do not reapply effects. |
| Reservation without a result, uncertain cost, expired lease or ceiling breach | Block automatic retry. Retain unresolved charges for reconciliation. A billing receipt alone cannot reconstruct a missing answer. |
| Settled valid answer, turn missing | Reuse the exact saved payload and result. Resume validation and local checks without another call. |
| Settled, known cost, explicit provider `length` finish, eligible role and retry remaining | Record the failed attempt. Request a fresh complete answer for the same turn under the next approved limit. |
| Timeout, HTTP failure, malformed JSON, schema violation, unknown finish reason or exhausted retries | Record a distinct failure and stop. No verdict or implicit continuation. |
| Valid reviewer rejection, counterexample or rejected Lean term | Follow the existing mathematical decision path. A disputed formal translation still stops for human review. |

For example, a round-two repair truncates on attempt 1. If its cost is settled and the plan permits another call, attempt 2 can complete that repair. The audit should show two charged operations, one repair turn, one new claim and a single transition to challenge. A crash after the second settlement must leave those counts unchanged.

For each fresh dispatch enforce the plan and root limits again. A pause or budget refusal records the blocking reason without consuming an attempt. A retry must have its own operation ID. After a crash between recording retry eligibility and reservation, derive the same next ID. If it already exists, inspect it before doing anything else. A successful recovery commits the turn, evidence links and claim transition once. Local computation may repeat after interruption. Reuse completed proof receipts by identity and test crashes around the separate formal proof write.

**First calibration profile** — Try 4,096 output tokens for the director, challenger and reviewer, and 8,192 for proposal and repair. Permit one doubling per truncated turn, with at most two extra calls per campaign. Reject schedules exceeding the configured output ceiling. Pin the schedule, reasoning settings, prompt versions, timeouts, retry policy and total call limit in the inspected digest. Keep the same role, model, objective and evidence on retry. Never send a prior partial draft to the independent reader. These are starting values for offline tests and an unscored pilot.

## 3. Show the actual cost of recovery

Keep [Provider.bound](lab/providers.py) and [transactional admission](lab/model_calls.py) as the default. A smaller `max_tokens` request alone does not establish a smaller billable ceiling. The current configuration distinguishes the requested answer limit from the declared output limit, which may include reasoning.

- At planning time print the largest reservation by role and retry tier, total call allowance, and conservative cost of the longest permitted path. Show whether the first request fits. Allow partial-budget plans with a visible warning.
- At refusal show the binding constraint, current spend, outstanding holds, required reservation and shortfall in integer nUSD. Compute plan, per-job, daily and lifetime headroom separately. A preview cannot authorize a dispatch.
- Reduce reservations only where the adapter can establish a hard upper bound for the exact serialized input, framing and all billable output including reasoning. Pin the accounting method and rates. Preserve shared-context constraints. Fall back to the existing bound whenever the guarantee is unavailable. Never use average usage or an estimated token count for admission.
- Test the historical shortfall of 16,360,000 nUSD, exact fit, one unit below, pending reservations, daily rollover and provider overrun. Verify a breach blocks further paid work. Test the fallback even if no tighter adapter is available.

## 4. Check mathematical evidence before reuse

**Director and author examples.** Add optional structured SAT examples to their schemas. Accept a reference to a prior measurement or a bounded CNF. Validate width, literal types, uniqueness within clauses, clause count and variable limits before computation. Treat numerical claims in prose as unverified. Require a checked example reference for any decision recorded as a refutation. Resolve new examples before passing the brief onward. Attach computed values and any discrepancy. If the example fails, remove its status as evidence and leave the director's proposed bound as a conjecture. Preserve the original response for audit. A pivot alone never changes a verdict.

**Bounded local challenge.** Start with a deterministic generator of clauses sharing one variable in both polarities with disjoint private variables. Enumerate widths up to the objective width and vary the number of clauses per sign. Include two clauses per sign at width four. This produces the 13-variable regression case without reading a trial answer file. Keep the existing hosted challenger limit of eight variables initially. Permit up to 13 variables and four clauses for the new local generator and structured director or author examples in the pilot. Record this family as exposed.

Pin generator version, order, formula count, CPU, memory and elapsed-time limits in the plan. Run expensive checks in a bounded local worker. Deduplicate canonical formulas, save progress by candidate ID and charge repeated work against the same limits after restart. Stop with incomplete coverage on exhaustion. A crashed or timed-out check cannot label a candidate safe. Measure runtime offline before enabling larger cases live.

**Evidence flow.** Before a claim exists, store director examples as measurements only. Once the challenge is saved, bind checks to the current proposal. Use [research_sat.check](lab/research_sat.py) to check previous witnesses first, then new structured examples, hosted challenges and generated candidates. Preserve source, canonical clauses, measured b and h, tree, checker version and coverage counts. For a potential violation of q b ≤ p h, run [direct replay](lab/replay.py) at height h and rule out fixed sets through floor(p h / q). Only successful replay may refute the matching frozen claim. A disagreement between local checkers stops the turn for investigation. A disagreement with an agent is recorded as feedback.

Return checked failures, failed inference, review objections and remaining obligations to the director and repair author. Link a revision to its parent and recheck all prior witnesses before treating it as a survivor. Keep the independent reader's existing restricted input. Finite survival leaves a claim open. Written acceptance yields at most a candidate proof. Formal acceptance still requires semantic approval and the local Lean and axiom checks.

## 5. Delivery and test sequence

Each change should be independently reviewable. Use simulated provider responses and real local checks through D. Keep live exercises separate from benchmark material.

| Change | Primary code | Required test before proceeding |
|---|---|---|
| A. Diagnose and measure | `model_calls.py`, `research_agents.py`, `research.py`, `pilot.py` | Distinguish explicit length from a generic error at the exact limit. Report unknowns and sanitized reasons. Reconcile historical calls without changing their records. |
| B. Account for attempts | `store.py`, `model_calls.py`, `research.py`, `__main__.py` | With retries disabled reproduce existing behavior. Test old roots, inherited turns, atomic reservation, separate counters, payload mismatch and duplicate delivery. |
| C. Enable bounded recovery | `providers.py`, `research.py`, `research_agents.py` | Inject length then success, repeated length, timeout, pause, insufficient funds and crashes before dispatch, after settlement and before turn commit. Assert exact request counts, charges, rounds and terminal states. |
| D. Check evidence and repair | `research_agents.py`, `research.py`, `sat.py`, `replay.py` | Reproduce (b,h) = (3,2), (2,2), (5,3) from self-contained fixtures. Break a witness, exhaust a worker, retry a refuted bound, restart before replay and interrupt after a Lean receipt. Check reader isolation. |
| E. Evaluate live | Campaign guide, status export and private trial report | Freeze the configuration, perform the restart exercise and report the full cohort below. Update the implementation plan with evidence and remaining failures. |

Extend [campaign tests](tests/test_research.py), [billing tests](tests/test_verifier.py) and [SAT tests](tests/test_sat.py). Run the complete offline suite with `python3 -m unittest discover -s tests` in the documented environment. Test both SAT and formal roles. A skipped required checker test leaves that path unverified.

## 6. Proposed Step 4 entry criteria

First run an unscored pilot to adjust limits. Then freeze the controller revision, models, prices, prompts, checker, question list, resource caps, restart schedule and scoring rules. Use at least 20 fresh, separately accounted live campaigns under that configuration. Include both SAT and formal tasks. Keep the answer keys outside agent contexts. Record every scheduled case, including failures and blocked starts. If the configuration changes, report the old cohort separately and start a new one.

| Measure | Proposed pass rule |
|---|---|
| Valid responses after recovery | At least 95% of logical turns with a reserved first attempt end in a schema-valid answer. Count exhausted or unresolved turns once as failures. Also publish first-attempt success, retry yield and cost by role. |
| Autonomous completion | At least 90% of scheduled campaigns reach a verified result, a justified director stop or a planned round end with a recorded result and open obligations. Count premature call or cost stops, intervention, invalid responses, stalls and missing reports as failures. |
| Live repair | At least one campaign saves a hosted challenge, undergoes a scheduled process restart before replay, reuses that response, commits one replayed refutation, identifies the failed inference and independently checks a revision against the witness without manual edits. |
| Integrity | Zero false acceptances on independently audited outcomes, duplicate charges for the same operation, cap breaches or unauthorized disclosures. Reconcile every reservation and match every verdict to evidence before passing. |

To avoid counting an immediate exit as success, require a checked attempt and an evidence-linked explanation for a director stop. Record a campaign that never dispatches as a failed start even though it contributes no turns to the response metric.

For the restart exercise use a test harness that interrupts after challenge settlement and relaunches the same approved digest. No substituted answer, prompt edit, replacement plan or cap increase qualifies. Record the old and new claim IDs, operation IDs, replay receipt, director decision and final scope. Report unresolved claims separately from infrastructure failures.

Publish raw counts and denominators in the private report, plus elapsed time, cost, search coverage and interventions per campaign. These thresholds are engineering targets for a small cohort. They do not establish theorem discovery rates or a gain over one agent. Step 4 still requires the [independent verifier controls](DESIGN.md#independent-verifier-test) and a fresh blinded comparison.
