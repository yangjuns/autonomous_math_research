# Mathematics lab roadmap

## Current status

Last reviewed 14 December 2026.

**Next priority — Step 4 verifier controls.** The [eight-worker Phase E cohort](../.lab/phase-e-eight/RESULTS.md) met the proposed Step 3.5 reliability gates. Refresh the independent verifier controls before starting a blinded comparison.

| Step | Status | Evidence still needed |
|---|---|---|
| 1. Live AI integration | Complete for single-slot campaigns | Retest billing and isolation when provider behavior changes |
| 2. Basic verifier calibration | Complete | Revalidate after relevant changes |
| 2.5. Comprehensive verifier testing | Initial testing complete | Fresh written and formal controls for the exact configuration used for scoring |
| 3. Autonomous research loop | Implemented and exercised live | Refresh evidence if the controller changes |
| 3.5. Autonomous research stabilization | Passed the proposed gates | Track invalid challenges and director overstatement |
| 4. Controlled benchmark | Pending | Blinded comparison against a single agent under equal limits |
| 5. Unattended operation | Pending | A 24-hour run with fault recovery and evaluator review |

This plan tracks delivery of the first single-slot lab. [DESIGN.md](DESIGN.md#implementation-order-and-acceptance-tests) owns the longer roadmap and its acceptance tests. The design milestone numbers below map the two schedules. Parallel dispatch, research monitoring and evaluation at scale remain later work.

Use the [README](../README.md) for setup, the [campaign guide](RESEARCH.md) for dispatch and the [verifier guide](VERIFIER.md) for proof recovery. Trial reports under `.lab/` are private local evidence and may be absent from another checkout. This plan grants no spending or disclosure authority.

## 1. Live AI integration

**Goal** — Run isolated hosted agents with enforceable spending limits. Covers the single-slot foundations of design milestones 1, 1a and 6.

- [x] Connect hosted providers through stateless requests. Keep credentials in the controller and restrict each role to its permitted inputs.
- [x] Bind approval to a frozen plan and enforce per-call, daily, lifetime and campaign limits before dispatch.
- [x] Persist reservations and settlements. Reuse completed responses after restart and hold unknown charges for reconciliation.

**Acceptance** — A paused or underfunded lab makes no new call. Replaying a completed operation creates no second charge. Agent requests exclude unrelated workspace data and prior private conversations.

**Evidence** — [Provider and billing tests](../tests/test_verifier.py), [campaign tests](../tests/test_research.py) and the [hosted trial](../.lab/research-01/RESULTS.md). Gemini was exercised live. A separate live OpenAI trial is unconfirmed.

## 2 and 2.5. Independent verifier

**Goal** — Distinguish correct reasoning from plausible errors under the [independent verifier test](DESIGN.md#independent-verifier-test). Corresponds to design milestone 2.

- [x] Separate semantic review of a translation from local Lean proof and axiom checks.
- [x] Preserve versioned receipts and support selective replay, downstream suspension and independent alternative proofs.
- [ ] Freeze fresh written proof pairs with independently recorded verdicts and first faulty steps. Include invalid arguments for true statements.
- [ ] Run both suites against the exact reviewer and checker intended for scored work. Repeat after relevant changes using unexposed controls.

**Acceptance** — In each suite, accept every correct control and reject every flawed control for the right reason. Require zero false acceptances. Report false rejections, wrong reasons, abstentions, timeouts and missing verdicts separately. An incomplete suite cannot pass.

**Evidence** — The [Gemini and Lean trial](../.lab/semantic-01/RESULTS.md) accepted 6 of 6 valid submissions and rejected 10 of 10 flawed ones. This small formal suite provides no estimate of written-proof reliability. The [earlier local trial](../.lab/blind-01/RESULTS.md) failed. See [semantic tests](../tests/test_semantic.py) and [reverification tests](../tests/test_reverification.py).

## 3. Autonomous research loop

**Goal** — Let a director choose questions, route proposals to independent challenge and review, and decide whether to repair, pivot or stop. Covers the implementation portion of design milestones 3, 3a and 3c.

- [x] Run hosted roles in fresh contexts and save their attempts, decisions and proposed methods.
- [x] Check SAT examples locally, replay counterexamples and test revised bounds against earlier failures.
- [x] Require semantic approval and a Lean check for operator-supplied formal targets. Keep written SAT arguments provisional.
- [x] Demonstrate the complete live repair path under Step 3.5. See cases 01 and 03 in the [private report](../.lab/phase-e/RESULTS.md).

**Evidence** — The [first campaign](../.lab/research-01/RESULTS.md) used eight calls costing $0.297768. The agents found a width-four example with h = 2 and b = 3. The reviewer rejected an unsupported general bound and the director pivoted. Three failed responses reached their configured output limits. The original errors did not preserve the finish reasons. The second draft did not finish. The separate follow-up counterexample and operator interventions receive no autonomous credit.

**Scope** — The current loop supports rational linear SAT bounds and fixed Lean targets. It cannot automatically formalize arbitrary SAT arguments. The width-four exercise is exposed and ineligible for blind scoring.

## 3.5. Autonomous research stabilization

**Goal** — Recover from known failures within the original approval and verify the evidence behind a repair. The [stabilization design](DESIGN.md#campaign-stabilization) incorporates the former Step 3.1 restart exercise and maps each change to code and regression tests. It covers recovery in design milestones 1, 1a and 3.

The [campaign guide](RESEARCH.md#configure-recovery-and-local-sat-search) covers the v2 plan, opt-in retry profile and local search.

- [x] **A. Diagnose failures.** Record sanitized provider outcomes, role, usage, cost, recovery decision and budget shortfall. Distinguish confirmed truncation from a generic failure at the token limit.
- [x] **B. Separate attempts from turns.** Persist each reservation under a unique attempt ID. Preserve round counts, restart behavior, historical records and shared charges.
- [x] **C. Recover within limits.** Pin role-specific token schedules and bounded retries in the plan. Retry only settled, explicitly truncated responses with known charges. Test crash boundaries and spending refusal.
- [x] **D. Check evidence before reuse.** Verify structured director and author examples, add bounded local SAT search and replay old witnesses against revisions. Keep the reader isolated.
- [x] **E. Demonstrate live recovery.** After an unscored pilot, freeze a fresh cohort and run the scheduled restart between saving a challenge and replaying it. Audit every turn, charge and verdict.

**Proposed acceptance** — Apply the [measurement rules](#step-4-entry-criteria) to at least 20 fresh live campaigns. Require at least 95% valid turns after recovery, 90% autonomous campaign completion and one independently checked live repair across restart. Require zero false acceptances, duplicate charges, cap breaches or unauthorized disclosures. Finite SAT checks leave a surviving conjecture open.

**Current evidence** — [Campaign tests](../tests/test_research.py) use simulated providers and real local SAT and Lean checks. They exercise a retry during repair, recovery after a Lean receipt, budget refusal, generator recovery and rejection of the false 3/2 bound. A copy of the original three plans reconciled to eight calls and $0.297768. The three historical failures still lack finish reasons.

**Live evidence, 14 December 2026.** [Partial cohort](../.lab/phase-e/RESULTS.md) · Three saved challenges survived process restart. Two repairs retested the replayed witness and left the revision open. Two truncated proposals recovered, including a Lean proof. Of 43 reserved turns, 39 were valid initially and 41 after recovery. Of 20 scheduled cases, five completed autonomously, one failed on an invalid challenge, one was stopped by the operator and 13 never started. Pilot and cohort cost $1.339868 across 53 operations with no outstanding holds. This interrupted cohort did not meet the completion gate. Hosted calls accounted for 97.8% of elapsed cohort time. These results are separate from the fresh cohort below.

**Throughput.** The [cohort harness](RESEARCH.md#phase-e-live-cohort) supports one to eight independent campaigns under shared transactional limits. The [offline benchmark](../.lab/phase-e-offline/scale.log) took 16.56 seconds with one worker and 5.14 with four. All configurations completed the same 80 simulated calls with 19 scheduled restarts and one Lean acceptance. In a [second offline benchmark](../.lab/phase-e-offline/scale8.log), four, six and eight workers averaged 5.13, 4.27 and 3.69 seconds over two runs each. The live cohort used eight workers with a different question list, so the relative live speedup is unknown. This limited mode leaves general parallel job scheduling for Step 6.

**Eight-worker Phase E, 14 December 2026.** [Report](../.lab/phase-e-eight/RESULTS.md) · [Audit](../.lab/phase-e-eight/audit.log) · [Calibration](../.lab/phase-e-eight/PROGRESS.md). All 20 fresh cases reached terminal records in 267.6 seconds. The 108 operations cost $1.5459946 with zero held. After two successful length retries, 105/106 turns were valid. Twelve Lean proofs and six SAT cases with evidence and open obligations meet the 18/20 completion gate. Case 07 sent an invalid challenge. Case 15 reached round end but overstated a candidate proof. Seven scheduled restarts reused settled challenges, including four explicit repairs that retested refutations. No integrity failures were found. Follow up on repeated variables, unsupported numerical prose in case 09 and missing formal obligations in case 15. The [separate 19-variable replay](../.lab/phase-e-eight/postcheck.json) refuted case 13’s conjecture outside the scored search.

## 4. Controlled benchmark

**Goal** — Measure whether the multi-agent workflow improves verified progress over a single agent. Requires fresh verifier controls from Steps 2 and 2.5 and a passing Step 3.5 evaluation. Covers the comparison in design milestone 3 and the [open-ended trial](DESIGN.md#open-ended-research-benchmark) in milestone 4.

- [x] Implement [L3 verified progress reporting](RESEARCH.md#l3-verified-progress-rate) for SAT lower bounds, explicit refutation targets and fixed Lean objectives. Report each campaign's strongest grade, evidence, P1+, P2+ and P3 rates across all scheduled cases. The [Phase E snapshot](../.lab/phase-e/PROGRESS.md) is retrospective calibration only.
- [ ] Freeze fresh objectives, starting evidence, number of matched pairs, scoring rubric and tie rules before either arm runs.
- [ ] Give both arms the same model, source access, tools, checker, job slots, restart conditions and limits on calls, elapsed time and dollars. Charge planning, retries and review to each arm.
- [ ] Isolate workspaces and blind the grader to the system and decision history. Preserve every outcome, including stalls.
- [ ] Compare verified progress first, then cost and time at equal progress. Report wins, ties, losses, false acceptances and unresolved obligations.

**Acceptance** — Every pair has reproducible inputs, a blinded grade, supporting artifacts and reconciled usage. A single pair is a case study. Apply the design's expansion rule before scaling or attributing a gain to the director alone.

## 5. Unattended operation

**Goal** — Run the selected configuration for 24 hours within approved limits. Depends on the Step 4 review. Covers design milestones 1b, 1c and 9.

- [ ] Freeze the workload, monitoring interval, cost ceiling, stop conditions and fault schedule.
- [x] Run [two-minute backups and restore drills](BACKUP.md). Recover stored SAT witnesses from GCS with paid dispatch disabled.
- [ ] Measure worst-case cloud recovery point age and catch-up time during the 24-hour run.
- [ ] Exercise a restart, an unavailable source and a deliberately stuck branch. Check that independent work continues where possible.
- [ ] Audit checkpoint recovery, duplicate calls, outstanding charges, idle periods and every manual intervention.
- [ ] Review the Workflow Evaluator's findings against the event log. Record proposed improvements and route workflow changes through owner approval.

**Acceptance** — Account for the full 24 hours. Preserve verified results across recovery, respect pauses and caps, and produce a private evidence packet. If the run stops early or needs unplanned intervention, record the failure and leave this step open.

## Stabilization test plan

The original Step 3.5 test plan and entry criteria follow. See [Step 3.5 results](#35-autonomous-research-stabilization) for the completed trials and remaining gaps.

Each change should be independently reviewable. Use simulated provider responses and real local checks through D. Keep live exercises separate from benchmark material.

| Change | Primary code | Required test before proceeding |
|---|---|---|
| A. Diagnose and measure | `model_calls.py`, `research_agents.py`, `research.py`, `pilot.py` | Distinguish explicit length from a generic error at the exact limit. Report unknowns and sanitized reasons. Reconcile historical calls without changing their records. |
| B. Account for attempts | `store.py`, `model_calls.py`, `research.py`, `__main__.py` | With retries disabled reproduce existing behavior. Test old roots, inherited turns, atomic reservation, separate counters, payload mismatch and duplicate delivery. |
| C. Enable bounded recovery | `providers.py`, `research.py`, `research_agents.py` | Inject length then success, repeated length, timeout, pause, insufficient funds and crashes before dispatch, after settlement and before turn commit. Assert exact request counts, charges, rounds and terminal states. |
| D. Check evidence and repair | `research_agents.py`, `research.py`, `sat.py`, `replay.py` | Reproduce (b,h) = (3,2), (2,2), (5,3) from self-contained fixtures. Break a witness, exhaust a worker, retry a refuted bound, restart before replay and interrupt after a Lean receipt. Check reader isolation. |
| E. Evaluate live | Campaign guide, status export and private trial report | Freeze the configuration, perform the restart exercise and report the full cohort below. Update the implementation plan with evidence and remaining failures. |

Extend [campaign tests](../tests/test_research.py), [billing tests](../tests/test_verifier.py) and [SAT tests](../tests/test_sat.py). Run the complete offline suite with `python3 -m unittest discover -s tests` in the documented environment. Test both SAT and formal roles. A skipped required checker test leaves that path unverified.

## Step 4 entry criteria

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

## Maintaining this roadmap

After each trial, update the status table, completed items, evidence links and next priority. Record the configuration, limits, actual spend, interventions and unresolved failures in the trial report. Keep failed trials available for comparison. Update the design when the architecture or acceptance rules change.
