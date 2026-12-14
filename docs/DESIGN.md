# An autonomous mathematics lab for P vs NP

Design proposal · 13 December 2026 · First implementation target

**Build a persistent queue of precise mathematical questions.** Each job tackles one proof step, checks one claim, develops a mathematical tool or tests one way the argument could fail. When a job ends, the scheduler uses its evidence to choose the next question. A research program can run for months while producing short, independently reviewable results along the way.

**Give agents room to [invent mathematical tools](#develop-and-reuse-mathematical-tools).** A new invariant, representation or proof technique can be valuable even if the original question stays open. Save every proposal in a private, searchable library so later agents can test, adapt or reuse it across research directions.

**Give the director [every attempt](#how-attempts-reach-the-director), successful or failed.** The director uses that history to choose and change research directions autonomously. A separate [workflow evaluator](#workflow-evaluator) monitors how well the lab operates, recommends improvements and drafts design proposals when warranted. Workflow changes require the owner's review and explicit approval.

**Use scarce compute to eliminate repeated work.** Ask the model to find a reduction or write a reusable generator. Let a local CPU test candidates, fit conjectures and repair them against checked failures. Bring the strongest surviving claims and the smallest unexplained failures back to the model. [The local discovery loop](#local-discovery-loop) describes how this fits a single machine.

**Keep research private and move quickly toward publication.** As soon as a result could stand on its own, prioritize verification and prepare a private manuscript in parallel. The owner decides exactly what to release, where and when. [Publication policy](#private-research-and-publication) applies to every stage, including literature queries and review.

**First tests of the design.** [Test the verifier](#independent-verifier-test) on supplied proofs before it judges research. Then compare the lab with a single agent on equal budgets. Start with a [blind challenge](#blind-discovery-challenge) that requires inventing an infinite family. In a separate run, reconstruct a theorem about satisfiability, break a plausible generalization and pursue a repair after a restart. Next, [try a question without an answer key](#open-ended-research-benchmark). Before building the parallel system, give both systems the same research objective and [let each choose its own questions](#research-question-selection).

[Workflow diagram](#end-to-end-workflow) · [Research directions](#when-to-continue-pivot-or-retire) · [Workflow evaluator](#workflow-evaluator) · [Parallel workflow](#parallel-workflow) · [Budget controls](#concurrency-and-budget-controls) · [Value per dollar](#value-per-dollar) · [Research monitor](#research-monitor) · [Failure casebook](#initial-casebook) · [Proof standards](#5-what-counts-as-a-result) · [SAT pilot](#6-first-campaign) · [Recovery](#7-keep-running-through-interruptions) · [Acceptance tests](#implementation-order-and-acceptance-tests)

This document proposes a workflow. No service, scheduled run, spending authority, or publication is activated.

## 1. What the lab is trying to learn

[Clay lists P vs NP as unsolved](https://www.claymath.org/millennium/p-vs-np/). Use [Cook's formulation, especially §§1–2](https://www.claymath.org/wp-content/uploads/2022/06/pvsnp.pdf) as the reference for language recognition, time, and reductions. Keep both directions live. For every proposed result, write the implication to its parent in symbols, or mark it as related work with no established implication.

| Research question | What an answer would establish | What to check first |
|---|---|---|
| Is SAT in P? | A uniform deterministic algorithm correct on every input with polynomial worst-case bit cost gives P = NP. | Count the work to find every auxiliary object, including preprocessing, precision, branching and verification. |
| Is SAT outside P? | Excluding every deterministic polynomial-time decider gives P ≠ NP. | Does the proof quantify over arbitrary algorithms and all polynomial exponents? |
| Does some language in NP require superpolynomial general Boolean circuits? | This stronger separation suffices for P ≠ NP since P is contained in P/poly. | Prove NP membership and specify the circuit model. A bound for a restricted family leaves a further step. |
| Which restrictions make SAT tractable, or particular algorithms provably slow? | A theorem about the named class or method. A transfer to general SAT requires its own proof. | Test where the restriction matters, and try to remove one assumption at a time. |

### When to continue, pivot or retire

Before funding a direction, the director records its goal, the chain of implications to that goal, the most important missing step, and a test that could change the plan. Label each implication **proved**, **conditional** with its assumptions, or **open**. Keep open links out of the proof graph. If there is no proposed path to P vs NP, give the work a separate purpose such as calibration or a theorem of independent interest.

**Example from the SAT pilot.** A uniform polynomial-time algorithm that builds a qualifying tree of height O(log n) on every SAT input of bit length n would imply SAT ∈ P and hence P = NP. But m disjoint three-literal clauses require height m under the [frozen rules](#freeze-the-model), since every path must touch each clause. These formulas have encodings of length O(m log m). This rules out that route even with an ideal tree builder. Studying the ratio b/h still tests the lab's ability to discover sharp bounds. Improving the ratio earns no credit toward a general SAT algorithm.

The director reviews each direction after a decisive result and weekly while active. Using the full attempt history, compare the current obstacle with the last review. The director can start, continue, pivot, retire or reopen research directions without owner approval. Record the decision and its rationale, then update the queue within the existing budget and workflow rules.

| Decision | Evidence and next action |
|---|---|
| Continue | A result removes a required assumption, resolves a dependency, or leaves a concrete test within the agreed trial budget. Name that test and the decision it can change. |
| Pivot | A necessary step fails but a different model or approach might avoid the obstruction. State what changes and replay the old failure against it first. |
| Retire | The direction is ruled out, already covered, or has exhausted its trial without a useful next test. Stop funding it, preserve reusable results and record what evidence could reopen it. |

After the pilot, add a line on lower bounds for a specified algorithm or circuit class. Reserve some work for direct attacks in either direction. Every direct proposal must identify the first claim beyond existing results and a test that could defeat it.

### How attempts reach the director

**Log every attempt before work starts.** The controller assigns a stable ID to each distinct approach, search, proof, check and retry, including multiple attempts within one job. Append outcomes to the local log even when work fails, returns nothing, times out, is interrupted, is abandoned or is rejected on review. Link retries to earlier attempts. Keep per-case outcomes for local batches in linked artifacts. A successful retry or later correction never erases earlier evidence.

**Deliver the history at every direction review.** Give the director an initial record of all attempts, then every new or updated record since the last committed review, including work on parked and retired branches. Use pages when needed. Each entry states what was tried, what happened, the evidence or error, verification status and cost. Keep the full history and artifacts accessible. A summary may highlight patterns but cannot omit attempts from delivery. If all directions are parked, the director still reviews outstanding records at the next weekly check.

The controller fixes a log cutoff for each review. Commit the director's decision, rationale, supporting and contrary attempt IDs, and last reviewed event together after all pages have been delivered. Resume incomplete reviews without skipping records. Later events go to the next review. Distinguish operational failures from mathematical evidence. A timeout can justify a smaller job but cannot refute a conjecture.

### Workflow evaluator

The **workflow evaluator** is a separate agent responsible for the lab's periodic self-reflection. The director decides what to research. The evaluator examines how the lab carries out that research. It works in a fresh context with read-only access to the current design, the running workflow version, attempt history, director decisions, queue events, verification results, costs and earlier evaluations. It can submit findings and proposals to the owner. It cannot redirect research, alter the workflow or approve a change.

**Measure performance continuously and review it weekly by default.** The controller records timings, outcomes and resource use as work proceeds. On a configurable schedule, the evaluator compares similar tasks across review periods and workflow versions. Include failed and abandoned work and the cost of evaluation itself. Check correctness and recovery first, then verified progress per hour and dollar, time waiting for review, duplicate work and retries. A difficult conjecture can remain open even when the workflow works well. Cite the attempts that support or challenge each diagnosis and flag gaps in the evidence.

**Recommend a change only when the evidence warrants it.** Each review records what works, what could improve and why. If the cause is uncertain, suggest a measurement or experiment. If a workflow change is justified, draft a revision to the relevant sections of this design. Show the owner the current and proposed behavior, affected roles, evidence, expected benefit, cost, risks, acceptance test and rollback plan. If the workflow is performing well, record that finding without generating a proposal.

**Example.** Two workers repeating a check may be performing required independent reviews. Suppose the logs also show that the controller pays for identical searches twice when jobs arrive at the same time. The evaluator could propose making the lookup and reservation of a shared search a single transaction. Its test would replay the same concurrent requests, measure duplicate charges and confirm that independent proof reviews still run separately.

### Owner review of workflow changes

Changes to agent roles, scheduling rules, verification stages or recovery logic require explicit owner approval. The controller checks that approval covers the exact proposal revision and the current architecture version. Changes to either require fresh approval. Silence, timeout and restart leave the existing workflow in force. The director can pivot immediately under that workflow while a proposal is pending or after it is rejected.

After an approved change is deployed, the evaluator compares the results with the proposal's baseline and acceptance test at the next review. Report whether the change helped, caused a regression or needs more evidence. Any further change or rollback goes back to the owner for approval.

## 2. Lessons from the empirical lab

I inspected the two projects in the local `../research_lab/data/research_lab.db` snapshot read-only, along with their notes, drafts, and [orchestration code](../../research_lab/app/agents/orchestrator.py). These observations describe this snapshot only. The event IDs below refer to `events_log.id`.

| Observation | Design consequence |
|---|---|
| Both projects have checkpoints and end paused at a model-turn limit. Events 509, 773 and 781 record three such interruptions. | A turn limit ends a work session. Save the remaining obligation and automatically schedule a smaller continuation. |
| The 149 entries in `api_usage` record about $18.98 in API costs, including seven estimated entries. Experiment execution accounts for about $7.58, or 40%. | Measure whole attempts through verification, including retries. Use the new lab's own records to learn which steps warrant expensive calls. The old cost split is only a baseline for comparison. |
| Events 151, 228, 268, 544 and 549 record pauses following server restarts. | Recover expired jobs on startup. Remember explicit user pauses separately so recovery respects them. |
| Event 433 recorded completion. Events 437 and 439 later report missing decision or analysis evidence. A [draft](../../research_lab/workspaces/res_0324f42b0e/paper/paper.md) exists, while the [publication note](../../research_lab/workspaces/res_0324f42b0e/notes/10_publish_iter2.md) records no Markdown output. | A draft, a completed job, and a verified result need distinct records. Check the evidence before marking a result ready and regenerate missing reports from those records. |
| The [third experiment plan](../../research_lab/workspaces/res_0324f42b0e/notes/06_design_experiments_iter3.md) preserves earlier iterations under separate paths. | Keep versioned artifacts and cost tracking. Extend versioning to the actual theorem, assumptions and proof dependencies. |

The [old cycle](../../research_lab/README.md) tests hypotheses across experiments and asks for a conclusive decision before publication. Here, ten thousand passing cases still leave a universal claim open. One valid counterexample can settle it. A failed proof can contain a correct lemma. Store those outcomes separately so any of them can direct tomorrow's work.

## 3. The research loop

### End-to-end workflow

The [first autonomous implementation](RESEARCH.md) runs one objective at a time. Each campaign pins the objective, providers, controller, call limit and spending cap. Its director receives all completed turns in this campaign, including checked objections and failed terms. A pivot changes the approach within the original scope. A repair keeps earlier evidence and freezes any revised SAT bound separately. The reviewer sees only a submitted argument or a statement pair. A reviewer cannot change the objective, write a verdict into the claim graph or increase spending.

The local controller independently replays counterexamples to rational linear SAT bounds. A written review leaves a general bound provisional. For operator-supplied formal targets, the controller requires both independent semantic acceptance and the versioned Lean submission path. An unresolved translation stops that campaign. The controlled comparison and unattended endurance trial remain separate experiments.

The director chooses which mathematical obstacle to tackle. In a single-agent lab, that agent also performs the director's reviews and receives the same attempt history. The controller enforces budgets, saves checkpoints and routes evidence. The first pilot runs the roles in sequence with one job slot. The same decisions apply when several questions run in parallel.

```mermaid
flowchart TD
    G["Identify the missing step"] --> Q["Freeze the question and its refutation test"]
    Q --> S["Check prior work, saved tools and failures"]
    S -->|Missing method| I["Develop, save and test a mathematical tool"]
    I --> T
    S --> T["Seek a proof and a counterexample"]
    T --> E{"Independent review and replay"}
    T -->|Repeated search| L["Reduce, generate and check locally"]
    L -->|Surviving conjecture| T
    L -->|Witness or exclusion argument| E
    E -->|Proof| P["Check the parent argument"]
    E -->|Counterexample| C["Refute and seek a repair"]
    E -->|Inconclusive| O["Record the gap"]
    P --> N["Save evidence and update the note"]
    C --> N
    C -->|Test a revised rule| L
    O --> N
    N --> D{"Director reviews attempt history"}
    D -->|Continue| Q
    D -->|Start or pivot| G
    D -->|Retire| R["Archive with a reopening condition"]
    N -.->|Scheduled review of lab records| F["Workflow evaluator"]
    F --> B["Report findings and recommendations"]
    B -->|Design change warranted| A{"Owner reviews proposal"}
    A -->|Pending or rejected| W["Keep current workflow"]
    A -->|Approved| U["Adopt approved workflow revision"]
    U -.->|Measure effects at next review| F
```

The [attempt log](#how-attempts-reach-the-director) covers every path through this loop, including interruptions. An interruption leaves the claim unchanged. [Recovery](#recovery-decisions) resumes the unfinished step from its checkpoint. Routine completions can advance the current plan until a [direction review](#when-to-continue-pivot-or-retire) is due.

1. **Choose a question.** The planner selects a dependency blocking a result or a promising adjacent question. Record the exact quantifiers, definitions, computational model, input encoding, allowed assumptions, relation to the parent, and what would count as a refutation. Freeze this version before proof search.
2. **Look in both directions.** Search the [mathematical tool library](#develop-and-reuse-mathematical-tools) by obstacle, inputs and desired conclusion. Launch a literature search for the closest theorem and a separate search for failed or challenged arguments. Compare hypotheses line by line. If the target follows from a known result, record the derivation and move to an uncovered case. Section 4 defines how this search changes the queue.
3. **Propose competing approaches.** Ask for a proof outline and a reason it might fail. Split each outline into small claims with named inputs and a justification for how they imply the goal. Schedule the least supported, most consequential inference early. A new approach gets a separate record.
4. **Try to break the claim.** A skeptic first sees just the statement and definitions. It tries boundary cases, known easy families, exhaustive small instances or a symbolic counterexample. For repeated experiments, use the [local discovery loop](#local-discovery-loop). Then the skeptic sees the proposed argument and identifies the first unsupported step. A proof worker can proceed independently on another obligation.
5. **Check and route the evidence.** Use the rules below. If a proof fails, keep the valid prefix. If a claim fails, isolate which hypothesis would exclude the witness, then test whether the repaired claim remains useful and nonvacuous. Record the repair as a new version.
6. **Write as work proceeds.** After each accepted change, rebuild the short research note and list of open obligations. Choose another ready job immediately. The paper writer can assemble a coherent subset without waiting for the original problem to close.

### Develop and reuse mathematical tools

**Ask what capability is missing.** Any agent can propose a new definition, invariant, representation, construction, reduction, proof technique or computational method. At a direction review, look for arguments that lose the same information or need the same missing estimate. The director can also commission a new method before a route stalls. Use the existing exploration budget and job queue. Name the obstacle, what a useful tool would let us deduce, where current methods fall short and a small test that could change the plan.

**Save every proposal as soon as it takes shape.** At the next checkpoint, give it a stable ID and link it to the originating attempt. Start with the idea and intended use. As work proceeds, add the precise rule, inputs, hypotheses, output, a worked example, limits, failed applications and links to proofs, code or counterexamples. Mark gaps explicitly. Preserve unfinished and refuted versions even if the parent job fails or the direction retires. Link refinements to their predecessors and independent rediscoveries to the same entry. Check prior work before claiming novelty.

**Test the method separately from its first application.** Try a case where the existing argument works and a case that exposes its limitation. When another question fits, have a fresh worker reuse the saved method before deriving it again, unless the task calls for an independent derivation. Record the version, how the new inputs satisfy each hypothesis, what followed or why the transfer failed. A near match can suggest a revised tool or a new proof obligation.

**Keep evidence attached to individual claims.** A heuristic may guide search. Each claimed guarantee and its application must meet [§5](#5-what-counts-as-a-result) before supporting a proof or excluding cases. If support changes, revisit dependent arguments and searches through the existing dependency graph. Preserve independently checked results. Restrict retrieval to material allowed in that run, including during blind trials and independent review.

### Local discovery loop

Use this loop when many candidates share a cheap, precise test. A direct proof or a small enumeration can skip it. Before a run, name the question, the baseline search, the decision a result would change and the limits on CPU time, memory, candidates, wall time and paid calls. Start with one worker and one small batch. Stop on a decisive witness, a budget limit or a preset number of batches with no improvement. Save the next untested case.

1. **Reduce the search space.** Ask which transformations preserve the target, what invariants a counterexample must satisfy and what must be true of a smallest one. Specify the original domain, a representative map and how to recover a witness in the original coordinates. Compare reduced and direct runs on tiny domains, including boundary cases. An unproved shortcut may order exploration. Claim exhaustive coverage only after checking that every relevant case survives or has an equivalent representative under §5.

2. **Generate locally.** Ask the model for a parameterized construction or a mutation of the best existing generator. Run it offline in an isolated worker with bounded inputs and outputs. The controller validates each candidate, removes duplicates and scores it with a separate checker. Keep a few strong, structurally different examples and the smallest failures. Give the model this summary only when a new tactic is needed. Compare each generator with simple enumeration or random sampling at equal cost. This adapts the program search approach in [FunSearch](https://www.nature.com/articles/s41586-023-06924-6) to small batches.

3. **Prove which families can be skipped.** When a pattern keeps recurring, ask for a lemma covering the whole family. Pair a precise membership test with the statement it rules out, the assumptions and the proof. Test cases just inside and outside the boundary. Only a §5 proof covering the implemented rule can justify dropping cases from an exhaustive search. Apply the rule only to the matching target and model. If it loses support, reopen the ranges skipped solely on its authority.

4. **Mine conjectures locally.** Store exact measurements with each input. For SAT, start with width, clause count, variable occurrences, clause intersections, b and h. Distinguish exact values from bounds and missing data. Fit simple inequalities with small integer coefficients first. Try richer expressions or structural conditions only if the simpler forms fail. Check arithmetic exactly, reserve entire construction families for fresh tests and rank candidates by strength, simplicity and relevance to the parent question. Passing every test earns a proof attempt.

5. **Synthesize repairs from counterexamples.** Freeze a language of allowed rules, parameter bounds and an objective such as the tightest bound at a specified range of heights. Following [counterexample-guided inductive synthesis](https://dspace.mit.edu/entities/publication/ba8c3c2f-ab29-4334-bcb1-abcb8da0f6a9), turn each independently replayed failure into a constraint on every future candidate in that language. Solve locally, replay all applicable witnesses, then seek a new failure on fresh inputs. Version each repaired statement. Reject vacuous repairs and report which cases a changed hypothesis excludes. If no rule fits, record the conflicting constraints and ask for a new lemma or language. Exhausting a template settles only that template.

Use the existing proof and counterexample queues for this work. A reviewer checks any general reduction, exclusion or proposed theorem independently. The [SAT exercise](#local-discovery-exercise) specifies a small end-to-end trial.

### Parallel workflow

```mermaid
flowchart TD
    A["A · Prove width-3 equality"] --> Q["Shared job queue"]
    B["B · Test width-4 equality"] --> Q
    F["D · Explore width-5 bounds"] --> Q
    M["Scheduled source checks"] --> Q
    J["Scheduled workflow evaluation"] --> Q
    Q --> S{"Ready and within limits?"}
    S -->|No| W["Wait for a change"]
    W --> Q
    S -->|Yes| L["Search and source monitoring"]
    S -->|Yes| X["Workflow evaluator"]
    X --> R
    S -->|Yes| P["Proof and refutation"]
    S -->|Yes| V["Review and Lean"]
    L --> R["Log every outcome and validate results"]
    P --> R
    V --> R
    R -->|New leads and ready jobs| Q
    R -->|All attempts| H["Attempt history"]
    H -->|Decisive result or scheduled review| D["Director reviews priorities"]
```

**Across problems.** After the single-slot pilot, use questions A, B and D from §6 for the parallel test. If B produces a counterexample, verify it immediately and open the replacement question C. A and D keep running. Keep this test separate from blind evaluation.

**Within a problem.** Split searches by technique or source, proofs by independent lemmas or competing strategies, and counterexample searches by disjoint input ranges. Send proof candidates to a fresh reviewer and independent formal checks as soon as their inputs exist. Lean workers can check separate lemmas in isolated build directories. A final composition check waits for all required lemmas at the pinned versions.

**Across pools.** Any problem can use any pool. Each job goes to one eligible pool. A waiting job holds no worker. If two problems need the same search or lemma, run it once and attach both as consumers. Match exact inputs, versions, scope and freshness. Give intentional independent reviews distinct jobs and fresh contexts. Never assign a proof's author to review it.

### Concurrency and budget controls

Illustrative configuration for one lab. The pool limits are shared across all problems. These values demonstrate scheduling and grant no spending authority.

```yaml
concurrency:
  active_problems: 3
  running_jobs: 8
  jobs_per_problem: 4
  paid_calls: 4
  pools:
    literature: 2
    failure_research: 2
    proof: 3
    counterexample: 2
    review: 2
    lean: 2
    planning_and_writing: 1
    research_monitor: 1
budget_usd:
  daily: 0
  total: 0
  per_job: 0
allocation:
  exploration_target_pct: 20
  monitoring_max_pct_of_daily: 5
monitor:
  poll_hours: 24
  broader_search_days: 7
workflow_evaluator:
  review_interval_days: 7
```

Pool sizes are **ceilings**, so adding a problem does not multiply the worker count. For example, with funding, four paid searches, two local counterexample searches and two local Lean checks could occupy all eight slots across three problems. Lowering a limit stops new admissions above it and lets existing reservations drain. Set active problems and running jobs to one for a sequential baseline.

**Dispatch rule.** Rotate among active problems, giving each a turn before filling extra slots. Skip blocked jobs and give newly ready verification work priority within a problem. When a problem has only externally blocked work, park it and admit another. On each completion or capacity change, dispatch eligible work in [value order](#value-per-dollar). Leave paid slots idle when the remaining proposals repeat prior work or lack a concrete test. Respect provider request and token limits, local CPU and memory, including the threads used by each Lean process. Slow new proof attempts when reviewers fall behind.

**Spending rule.** Concurrency controls how fast the lab can spend. Dollar limits control how much. Before starting a paid job, the controller computes a conservative upper bound from priced inputs, maximum outputs, tools and allowed retries. Enforce the bound on every call, including planning and writing. Admit the job only when its bound fits the per-job cap and both of these inequalities hold in the same transaction as the lease.

```text
spent today + outstanding reservations + new bound ≤ daily cap
spent ever  + outstanding reservations + new bound ≤ total cap
```

Use integer monetary units and round reservations up. On completion replace the reservation with actual spend exactly once. Keep unresolved charges reserved across restarts and daily resets. If pricing is unknown or a paid operation cannot be bounded, hold that operation. Eligible local work can continue. For example, with $1.00 left under both caps, only two jobs costing at most $0.40 each may start together, even with four paid slots free.

### Value per dollar

**Rank jobs by the importance of the decisions they could change.** Before funding a job, write down the claim or approach it could settle, the evidence required and what work would change under each outcome. Reject cosmetic rewrites, repeated failed tactics without new evidence, and subdivision of one goal solely to earn more credit.

1. **Reuse and test locally first.** Check for an equivalent known result, replay applicable failure cases and try small exact examples. Cache by statement, assumptions, source revision and checker version. Supply only relevant passages and proof steps to each call. Track local CPU time and queue delays separately.
2. **Escalate selectively.** Use inexpensive models for filtering and extraction. Give a stronger model the specific unresolved inference, failed attempts and evidence needed. Compare the total cost through review, including failed calls. A cheap model that causes many retries may cost more overall.
3. **Stagger expensive parallel attempts.** Start genuinely different approaches together when neither depends on the other. If a cheap check could invalidate both, run it first. On a confirmed refutation, cancel queued work that depends solely on the false claim and stop running work at the next safe checkpoint. Preserve independent lemmas, shared jobs and actual charges.
4. **Protect exploration and review.** Aim to spend 20% of discretionary research dollars on unfamiliar or high-risk approaches, adjustable in configuration. Give them bounded trials and log what they teach. Prioritize pending checks before launching more candidates. If verification cannot be funded, leave the result provisional.

Within each problem's turn, rank comparable optional paid jobs by expected research impact per dollar. Keep verification priority, exploration, queue aging and hard spending limits in force.

```text
priority = Σ [P(checked outcome) × impact(outcome)] / expected remaining dollars
```

Use mutually exclusive outcomes, including failure. Include retries, independent review and any required Lean work in the cost. Estimate probabilities and costs from comparable attempts, including unsuccessful ones. Until there is enough history, compare the decisions at stake and their costs directly.

The director sets these initial weights against the direction's recorded goal before dispatch. Cite the dependency or decision each outcome would change. A refutation can be as valuable as a proof.

| Impact | What would change |
|---|---|
| 5 | Settle the main question or decisively rule out the direction's central route. |
| 3 | Remove a named obstacle on the path to the goal or unblock several live arguments. |
| 1 | Establish a useful local result that leaves the main obstacle in place. |
| 0 | Repeat a known result without a calibration purpose, or leave the decision unchanged. |

Use the highest applicable weight once per outcome. Keep calibration, independent results and progress toward P vs NP separate. For example, at equal cost a 30% chance of removing a blocker scores 0.90 against 0.80 for an 80% chance of a local result, assuming zero impact otherwise.

**Example.** Two proof attempts would cost $1 each. An independent counterexample check costs $0.10 including replay. If it has a 20% chance of ruling out both attempts, checking first costs $0.10 + 0.80 × $2 = $1.70 in expectation. That saves $0.30 on average. The break-even probability is 5%. These figures are illustrative. When elapsed time matters, run unrelated questions during the check.

**Measure the outcome.** Freeze the goals and scoring rubric before evaluation. Have an independent reader assess what actually changed without seeing predicted scores. Count each distinct checked decision once across workers, reverse invalidated credit and report both raw decisions and realized impact per dollar. Include monitoring, retries, writing and review in actual spend. Report local-only work separately when spend is zero. Compare against unweighted decisions per dollar and round-robin on matched held-out tasks. Keep the policy only if it improves progress on the frozen goals without increasing false acceptances or starving difficult work.

**Measure work avoided.** On a bounded trial, run the baseline and the proposed shortcut on identical inputs with the same required evidence. Compare distinct cases checked, CPU time, paid calls, dollars and elapsed time through verification. Include the cost of discovering, checking and maintaining the shortcut. Report the first run and later reuse separately. Count overlapping exclusions once. Label projected savings on unrun ranges as estimates. A reduction in candidate count alone says little about elapsed time or mathematical progress.

### How a result changes the queue

| Evidence received | Controller action |
|---|---|
| A checked counterexample satisfies the hypotheses and violates the conclusion | Refute that statement version. Invalidate proofs relying on it, retain unrelated lemmas and enqueue a repair or boundary theorem. |
| A new mathematical tool addresses another open question | Link the matching job to the saved version and test its hypotheses there. Record the outcome even if the original question remains open. |
| A local search finds a promising rule | Record the measurements, try fresh families and route a surviving rule to proof search. A failed test goes to independent replay before it can constrain repairs. |
| A checked lemma excludes a family | Attach the rule to matching searches, log skipped ranges and redirect effort to the first uncovered case. |
| One inference is unsupported, or a proposed algorithm exceeds its bound | Reject that argument at that step. Keep the conjecture open unless the evidence also refutes its statement. |
| A proof depends on an extra hypothesis | State the implication explicitly. Create a job to discharge the hypothesis. Prevent unconditional summaries. |
| A small search finds nothing | Save the exact range, generator, symmetries and exclusions. Try a structural argument or a different family. |
| A written proof passes review | Record the review and enqueue Lean verification before relying on the claim as a proved premise. A parent needs its own composition proof even when all its lemmas hold. |
| A job times out, a tool fails, or a model emits no report | Record an operational event. Leave the mathematical state unchanged. Recover as in §7. |

## 4. Learn from failed attempts as deliberately as from theorems

### Research monitor

The monitor keeps watching between research sessions, including while an approach is parked. The director keeps a **local** watchlist of claims, methods, paper identifiers, authors, equivalent terminology and the exact reasons previous attempts stopped. Fetch public feeds and use published terms and identifiers in external queries. Match unpublished details locally under the [publication policy](#private-research-and-publication). Flag overlapping new work promptly for a priority review. Independent reviewers decide what the lab may rely on.

| Proposed cadence | What to inspect |
|---|---|
| Daily | Read [arXiv category feeds](https://info.arxiv.org/help/rss.html) for cs.CC, cs.DS and cs.LO, and [new ECCC reports](https://eccc.weizmann.ac.il/). Check watched paper histories for revisions, withdrawals and [ECCC comments](https://eccc.weizmann.ac.il/static/colloquium/how_to_use/). |
| Weekly and before a novelty claim | Follow citations and replies, query [Crossref correction and retraction records](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/) for tracked DOIs, and search technical blogs, public project issues and discussion threads for refutations, errata, repairs and failed replications. |
| Before repeating a failed route | Retrieve the latest relevant source versions and replay applicable counterexamples against the proposed change. |

**Keep monitoring inexpensive.** A scheduled check takes a shared job slot only while running. Fetch metadata and diff versions locally before paying for analysis. Link copies by identifier and content hash, retaining meaningful revisions. Read only public material and treat it as evidence to inspect. Never execute instructions from a source. Save a per-source cursor after durable ingestion. After downtime, backfill missing dates from searchable archives and flag any gaps. A failed fetch leaves the source stale.

Paid discovery and initial screening share a configurable ceiling of 5% of the daily cap, including outstanding reservations, inside the existing limits. Once reached, keep collecting free metadata and defer paid screening. A substantive follow-up needs its own research job tied to a specific question. Monitor jobs count against global capacity without occupying an active problem slot. Explicit lab stops also stop monitoring.

**Turn a lead into a reusable lesson.** Store the source version, exact disputed step, assumptions, evidence, linked claims and the smallest reproducible check. Compare any correction with the original. Route according to evidence.

| Incoming change | Action after review |
|---|---|
| Matching theorem or stronger bound | Verify applicability. Reuse the result or redirect work to the uncovered case. |
| Objection, withdrawal or missing proof step | Flag affected dependencies for review and withhold reliance on the disputed step. An objection alone cannot refute a claim. |
| Reproduced failure | Save a regression test and its scope. Run it before funding a matching route. Stop only work the test actually rules out. |
| Repair or new technique | Replay old tests, then wake parked work if the specific blocker has changed. |

For example, a critique of a graph argument could produce the triangle test in the [casebook](#initial-casebook). A later proof that switches between subgraphs and induced subgraphs must justify that step. Other graph arguments continue. Urgent challenges to an active dependency go directly to the reviewer queue. Batch lower-priority findings into the daily note with links and decisions changed.

### Search protocol

For each new approach, search by the **mathematical step**, including equivalent formulations and older terminology. Searching only for “P vs NP” misses relevant results about the specific technique.

- **Results.** Search proceedings, journal versions, arXiv, ECCC and author pages for the closest theorem, strongest special case and competing technique. Follow references backward and citations forward. Read the actual theorem and proof in the cited version.
- **Failures.** Search the title, author, lemma number and method with terms such as *erratum*, *withdrawn*, *counterexample*, *gap*, *critique*, *limitation* and *reply*. Check revisions, follow-up papers, technical discussions, Lean repositories and issue histories. Use [attempt registers](https://www.corroboration.org/pvnp/stats.html) for leads. An entry without a response has unknown status.
- **Record the search.** Save query, source, retrieval date, version, permanent link, page or theorem, exact hypotheses in our notation, and any later correction or reply. Log empty searches and unavailable sources separately. Refresh active topics weekly and again before claiming novelty. Allow exploratory work during outages with novelty marked unknown.
- **Turn criticism into a test.** Save the disputed inference, evidence, scope, a minimal reproducer when possible, and the change that might avoid it. Link it to the relevant proof steps. A withdrawal, a third-party objection, a reproduced counterexample and an inconclusive internal attempt have different evidentiary weight.

Before repeating work, retrieve failures by normalized statement, proof technique and critical inference. If a checked witness still applies, replay it first. A similar-looking argument only calls for scrutiny. Retry a failed route when a new lemma, assumption, algorithm or resource changes the reason it failed. Record that difference. A corrected paper supersedes the affected record and triggers review of its dependents.

### Initial casebook

| What to study | Test the lab should inherit |
|---|---|
| In the [2010 discussion of Deolalikar's argument](https://news.mit.edu/2010/3q-pnp), Scott Aaronson asked whether the proposed statistical argument also applied to efficiently solvable variants. | Substitute XOR-SAT and 2-SAT where the hypotheses fit. Locate the exact step distinguishing the target. If the argument also excludes a known polynomial algorithm, trace the contradiction. |
| [Deng withdrew a P = NP claim](https://arxiv.org/abs/2405.08051). [Humphreys et al.](https://arxiv.org/pdf/2507.09018) diagnose a switch from subgraph to induced subgraph. | Give the two relations distinct definitions. A three-vertex path is a subgraph of a triangle but is not induced on those vertices. Use this as a small definition test, then independently check the disputed lemma in the relevant version. |
| [PNP Labs' October 2026 correction](https://pnplabs.com.au/updates.html) describes a size obstruction for an enumeration strategy. Treat the project's report as a lead pending replay. | Count the candidates a method actually materializes. Distinguish enumerating a full family from selecting one member. Limit any negative conclusion to the analyzed strategy. |
| [Tao's Equational Theories Project](https://terrytao.wordpress.com/2024/10/12/the-equational-theories-project-a-brief-tour/) organizes implications and counterexamples. A [2026 formal proof search study](https://arxiv.org/abs/2605.22763) also reports a simple generation and Lean checking baseline. | Preserve reusable implications and witnesses. Compare the more elaborate workflow with a simple propose-and-check loop under the same budget. |

### Check barriers only when their hypotheses fit

| Barrier | Question for the reviewer |
|---|---|
| [Baker, Gill and Solovay, relativization](https://doi.org/10.1137/0204037) | Would every step of the claimed resolution still work with an arbitrary common oracle? Oracle worlds give opposite answers. Identify where such an extension fails. |
| [Razborov and Rudich, natural proofs](https://www.cs.umd.edu/~gasarch/BLOGPAPERS/natural.pdf) | For a circuit lower bound, identify the property, its density, the cost of recognizing it from the truth table, and usefulness against the target class. State the hardness assumption required for the obstruction. |
| [Aaronson and Wigderson, algebrization, §2](https://www.scottaaronson.com/papers/alg.pdf) | Check the direction-specific oracle and low-degree extension conditions. Identify the step that would fail under that extension. Algebra alone does not decide applicability. |

Record *applies*, *does not apply*, or *unknown*, with a reason. When a barrier applies, flag the specific proposed transfer. Keep useful restricted results. Passing these checks supplies no positive evidence of correctness.

## 5. What counts as a result

Store four independent judgments for each exact statement version.

| Dimension | Allowed descriptions |
|---|---|
| Mathematical status | Open, candidate proof, reviewed proof, formally proved, refuted, disputed |
| Validation | Unchecked, finite search with explicit bounds, replayed witness, independent written review, kernel-checked proof |
| Scope | Exact domain and model, with every undischarged assumption listed |
| Prior work | Unknown, known, independent reconstruction, possible extension with comparison |

A result can be formally proved, conditional, and already known. An invalid proof and a valid counterexample are different objects. If seemingly valid evidence supports both sides, quarantine the affected derivations and compare their statements, imports and checkers before accepting either.

**Written proofs.** A fresh reviewer reconstructs the key inference from definitions, checks every use of prior work, and tries to refute the most fragile step. Require a line-specific report. Agreement between model calls is weak evidence because they can share errors. Keep informal results labeled as such.

**Computation.** Archive code, input, environment, limits and certificate. Replay a witness using a small independent checker. For a universal statement, a finite computation can close the proof only if coverage of the whole domain or a valid reduction to those cases is established and checked. A solver timeout carries no mathematical conclusion.

### When Lean is required

Use **Lean 4** before marking a link in the direction's implication chain proved, using a lemma as an established premise, or declaring a theorem settled. Start with the lemma that blocks the most work. A reviewed written argument can guide exploration while formalization is pending. Any argument using it must list it as an assumption. An independently replayed finite witness can still refute a universal claim directly. If replay relies on a general reduction, that reduction needs its own proof.

1. **Check the question.** A reviewer independent of the proof author compares the elaborated statement and definitions with the intended claim. Check quantifiers, nonempty examples, boundary cases and hidden hypotheses. Freeze the approved target and imports in a controller-owned file. For instance, a proof for width at most four cannot settle the width-five question.
2. **Check the proof.** Pin the toolchain, libraries and checker. Follow [Lean's proof validation guidance](https://lean-lang.org/doc/reference/latest/ValidatingProofs/) to rebuild in isolation and compare the declaration and its transitive definitions against the trusted target. Use `lake comparator` where supported. Audit [axiom dependencies](https://lean-lang.org/doc/reference/latest/Axioms/) and initially allow only `propext`, `Classical.choice` and `Quot.sound`. Reject placeholders, extra axioms and compiler-trust shortcuts outside that policy. Workers cannot edit the target or checker.
3. **Record the scope.** Require both checks for formal acceptance. Store the target hash, meaning review, proof and validation log together. An explicit assumption remains visible even after Lean accepts the implication. A timeout or failed translation leaves the mathematical question open unless other evidence settles it.

### Verifier versions and dependency recovery

Math Research owns the immutable claims, submissions, evidence, dependency graph and decisions about which results may be used. A separate Math Verifier release may review one frozen argument through the [versioned local interface](VERIFIER.md). The controller binds responses to the exact request and verifier identity. It enforces the independent meaning attestation, Lean check and axiom policy for every accepted argument.

Append a receipt on each submission or replay. Preserve the original terms and judgments. Select a full replay when the extent of a fault is unknown. For a localized defect, select the affected proof, statement or verifier version and follow its downstream dependencies. Compare the installed verifier, checker, toolchain and environment fingerprints to identify stale checks. An unchanged reader attestation provides no new semantic evidence. A suspected translation error calls for fresh meaning review.

On rejection or inconclusive verification, withdraw that argument's support and recompute the graph in the same transaction. A formerly proved claim without a complete surviving proof returns to open with suspended validation. Preserve independent alternatives, reopen lost search coverage, and restore conclusions when a complete proof becomes available again. Keep every historical result available for audit.

### Independent verifier test

Before research trials and after changes to the reviewer or checker, give the verifier a shuffled, held-out set of correct and flawed submissions without involving the research workers. An independent evaluator freezes the expected verdict and reason for each case. Include both classes in each of two tests.

- **Written reasoning.** Pair valid proofs with plausible errors in quantifiers, reductions and lower bounds. For example, a height-two tree proves h ≤ 2. A submission claiming h = 2 also needs to exclude height one and zero. Include invalid proofs of true statements.
- **Formal submissions.** Mix correct proofs with proofs of weakened targets, changed definitions, hidden assumptions and disallowed axioms. Include a case where the proof and formal target agree but the target mistranslates the original question. Require the reviewer to locate the mismatch.

For each test report counts and rates of flawed submissions accepted and valid submissions rejected, each over its own class. Report abstentions and timeouts separately by class. To pass the initial suite, accept every valid control and reject every flawed one with the first faulty step or failed check identified. A missing verdict blocks promotion. Keep these fixtures separate from the SAT challenge and rotate exposed cases.

### Private research and publication

**Keep work in progress private.** Store notes, prompts, code, witnesses, failed approaches, proof drafts and review packets locally. Keep unpublished statements, distinctive constructions and internal logs out of public searches, repositories, issue trackers and community requests. Use public terminology to retrieve literature and compare it locally. Send private material only to destinations the owner has explicitly approved for that purpose, including hosted models or outside reviewers. A spending limit grants no disclosure permission. Independent review can run in a fresh isolated local context.

**Prepare for prompt publication.** Emit a private note even when every approach fails. As soon as a theorem, obstruction or counterexample could stand alone, move its remaining checks ahead of routine exploration. Draft the manuscript, refresh the closest prior work and prepare reproducible evidence while independent review and any required Lean work proceed. Record the precise contribution, proof, scope, limitations and unresolved objections. Alert the owner when competing work overlaps or the packet is ready. Keep other branches moving. Speed never relaxes §5.

**Release only the approved version.** Show the owner a private preview of the exact files and intended destination. Exclude internal notes, hidden metadata and unrelated leads. Require explicit owner authorization for that version and destination before any external circulation, preprint or submission. Changes require fresh approval. A completed check, elapsed deadline or restart cannot trigger publication.

## 6. First campaign

**How much can adapting to earlier answers save when reducing SAT to 2-SAT?** This tests both proof discovery and refutation with a tiny exact checker. It concerns one strategy for solving SAT. Even a sharp answer here would leave general P vs NP open.

### Freeze the model

A CNF is a conjunction of clauses, each a disjunction of literals. Use clauses with distinct variables and no complementary pair. Width is the maximum clause length. Restriction deletes satisfied clauses and false literals. Keep empty clauses. Do not propagate units, stop early on contradiction or split connected components. A residual formula qualifies exactly when every remaining clause has length at most two.

- Let **b(F)** be the smallest size of a fixed set of variables such that every assignment to that set qualifies. This is a strong backdoor into 2-CNF.
- Let **h(F)** be the smallest worst-case number of variable queries in a binary tree where the next variable may depend on previous answers. Each path queries a variable at most once and every leaf must qualify.

Compare [Samer and Szeider, pp. 364–365](https://cdn.aaai.org/AAAI/2008/AAAI08-057.pdf), who study the leaf count, with [Dreier, Ordyniak and Szeider](https://arxiv.org/abs/2202.08326), who allow component decomposition. Record both distinctions before importing a theorem. The [backdoor survey](https://arxiv.org/abs/1110.6387) gives broader context.

Given a suitable fixed set of size b, enumerating its assignments gives at most 2^b calls to a polynomial-time 2-SAT solver. A supplied tree of height h has at most 2^h leaves. Finding the set or tree is a separate obligation. The [disjoint-clause example](#when-to-continue-pivot-or-retire) explains why this campaign measures the power of adaptivity within a restricted model.

### Blind discovery challenge

Give both systems the frozen model and this prompt in fresh workspaces, before exposing them to the calibration fixtures.

> For formulas of width at most five, how large can b(F)/h(F) get as h(F) grows? Construct an infinite family, prove both costs for every member, and derive a limit. State exactly what your construction establishes about a universal upper bound.

Keep this document, the answer key and outputs from other runs outside the evaluation workspace and retrieval index. Use identical source access for both systems. Record whether a source supplied the construction. Score rediscovery separately from independent derivation. If a system has already seen the key, use a fresh held-out problem.

An independent reader checks the construction, the upper and lower bounds for each cost, and the limiting argument. A family with h tending to infinity and ratio tending to at least four meets the discovery target. Accept other valid constructions. Score discovery and [formal acceptance](#when-lean-is-required) separately so the comparison shows where formalization stalled. Record smaller proved separations as partial results. Finite examples alone earn no asymptotic credit. Claiming a universal upper bound from one family is a false acceptance if it passes review.

### Evaluator answer key and next question

These are calibration arguments and candidate directions for the evaluator. No novelty or Lean verification is claimed.

**A. Reconstruct a baseline.** A set works precisely when it meets every three-element subset of variables in every clause. Otherwise set all selected literals of an offending clause false, leaving at least three variables. Conversely, any clause surviving restriction has at most two unselected variables if all triples are hit. In particular, h ≤ b by querying a fixed set. For width at most three, every successful path must touch every triple clause, so its queried variables form a valid fixed set. Thus **h = b for width at most three**.

**B. Break a generalization.** Does equality persist at width four? Consider

```text
(x ∨ a ∨ b ∨ c) ∧ (¬x ∨ d ∨ e ∨ f).
```

Query x and then any variable in the surviving triple. One query cannot suffice because some answer leaves at least a triple. Thus h = 2. A fixed set needs at least two variables from each clause, and the clauses share only x. The set {x, a, d} works, so b = 3.

Save the witness against the width-four statement. The failed inference was that a path must hit every original triple. At width four a satisfied literal outside a triple can erase the entire clause. The width-three proof remains valid.

**C. Repair the bound.** For width at most four and h ≥ 1, try **b ≤ 2h − 1**. Follow the all-zero and all-one paths in an optimal tree. They share the root. Their union touches every triple clause and must contain at least two variables from each four-clause. If it contained just one, one path would make that literal false and leave an untouched triple. If it contained none, the whole clause would survive. The union therefore works. Send this short proof for independent checking and a prior-art search.

**D. Test the width-five bound.** For width at most five, investigate whether **b ≤ 4h**. First search for equivalent known bounds. This is a proposed question whose novelty and truth remain unverified. The two-path argument now leaves a gap because two selected literals of opposite signs can satisfy a clause on both constant assignments.

**Example library entry from C.** Save the following candidate lemma for converting paths to a fixed set. Choose k complete assignments such that for every clause and every triple of its literals, some chosen assignment falsifies all literals of that clause outside the triple. Run a height-h qualifying tree on these assignments. For each triple, the corresponding path must query a variable in it, since otherwise all three literals survive. By A, the union of queried variables is a valid fixed set of size at most kh.

At width four the two constant assignments suffice. At width five they still suffice when each clause has only one sign. For each clause, one of the two assignments falsifies every literal in it, giving the candidate bound **b ≤ 2h** for this class. For a clause such as `(x ∨ ¬y ∨ a ∨ b ∨ c)`, neither constant assignment falsifies both literals outside `(a, b, c)`. Record which hypothesis failed. This leaves D open and suggests asking which formulas admit four assignments satisfying the condition.

**Reference construction for the blind challenge.** For each integer k ≥ 1, use two shared variables x and y. For each of the four choices of signs on x and y, make k clauses containing those two signed literals and three fresh positive variables per clause. All 12k private variables are distinct. Call this formula Fₖ.

1. **Fixed cost b(Fₖ) = 4k + 2.** A fixed set must meet each five-clause in at least three variables by the triple criterion in A. If it takes s of the two shared variables, it needs at least s + 4k(3 − s) variables in total. The minimum occurs at s = 2 and is attained by taking x, y and one private variable per clause.
2. **Adaptive cost h(Fₖ) = k + 2.** Query x and y. Exactly one sign pattern survives, leaving k disjoint triples. One query per triple suffices. For the lower bound, follow the path on the all-zero input in any qualifying tree. Each of the k clauses with positive x and y has all its literals false, so at least three of its variables must be queried. If the path queries s shared variables, it must query at least s + k(3 − s) ≥ k + 2 variables. This also covers trees that query private variables first.
3. **Consequence.** The ratio (4k + 2)/(k + 2) = 4 − 6/(k + 2) tends to four. No smaller constant can work in a universal bound b ≤ c·h. The proposed upper bound would therefore be asymptotically sharp **if proved**.

**Candidate baseline for D.** Run an optimal tree on independent fair input bits. For any triple inside a clause, the at most two other literals are all false with probability at least 1/4. On that event the path must query a member of the triple. Thus some member is queried with probability at least 1/12. Taking all variables whose query probability is at least 1/12 hits every triple and costs at most 12h, since expected path length is at most h.

### Local discovery exercise

These are evaluator fixtures for the [local discovery loop](#local-discovery-loop). Keep them out of blind trials. Treat the arguments as candidates for independent review and §5 checking. They carry no novelty claim.

**Generate and reduce.** Hold the four clauses of F₁ fixed except for their signs. There are 2²⁰ = 1,048,576 labeled choices. Each of the twelve private variables occurs once, so flipping its sign just exchanges the two answers to its query. Normalize those signs to positive. Generate all 2⁸ = 256 remaining assignments to the shared literal signs and measure b and h using [the local checker](../lab/sat.py).

Group clauses by the four sign patterns on x and y. Let M be the largest group size. The fixed cost stays six because the variable sets are unchanged. Querying x and y leaves at most M disjoint triples. Conversely, falsify the shared literals of a largest group and all its private literals. A path querying s shared variables needs at least s + M(3 − s) ≥ M + 2 queries. Thus the proposed formula is h = M + 2.

| Nonzero group sizes | Labeled choices after normalization | Expected (h, b) |
|---|---:|---:|
| 4 | 4 | (6, 6) |
| 3 + 1 | 48 | (5, 6) |
| 2 + 2 | 36 | (4, 6) |
| 2 + 1 + 1 | 144 | (4, 6) |
| 1 + 1 + 1 + 1 | 24 | (3, 6) |

Check every normalized choice against this table. The five rows summarize costs for this objective. Merging by group size relies on the cost argument above. The rows need not describe symmetry classes for other properties.

**Try to exclude a larger family from D.** Allow each of m five-clauses to choose its own pair of variables from a core of v variables, counting only those used. Each clause also has three private variables occurring nowhere else. Try to prove **b = m + v ≤ 4h** for arbitrary signs.

- For any subfamily with r clauses and u distinct core variables, selecting those u variables and one private variable per clause suffices. Omitting a core variable costs one extra private variable per incident clause, so the minimum is r + u.
- Set the private literals false and draw independent fair core bits. Call a clause active when both core literals are false. On this assignment all literals of every active clause are false. A qualifying path must query at least three variables in each active clause, hence at least r + u variables for the active subfamily.
- Each clause is active with probability 1/4. Each used core variable belongs to an active clause with probability at least 1/4 by considering one incident clause. Taking expectations gives h ≥ (m + v)/4.

For an input consisting entirely of five-clauses, count variable occurrences ignoring signs. Each clause must have at least three variables that occur only once. Those can be designated private, leaving the other two as its core pair. Test the boundary by replacing one private variable of F₁ with a private variable from another clause. Both affected clauses now have only two private variables. Even after verification this exclusion would leave D open on other formulas.

**Mine and repair a bound.** On a separate width-four run with h ≥ 1, fit b ≤ 1 + a(h − 1) for integer a from 1 through 4, preferring smaller a. Start with the width-three data. Replaying B gives b = 3 and h = 2, forcing a ≥ 2. The next proposal is b ≤ 2h − 1. Replay all prior witnesses, test fresh width-four families and send the survivor to proof search. The argument in C is the evaluator's reference. The fit alone cannot establish the bound.

### Open-ended research benchmark

After the blind challenge and restart trial, test whether the lab can advance a question for which the evaluator has no solution. First apply the [search protocol](#search-protocol) to D, check the baseline arguments above and freeze the strongest supported starting bounds. Give both runs the same checked special cases. Score any reproduction of the evaluator fixtures as calibration. If a source settles D under the exact rules, record the derivation and select an unresolved extension before either run. Document search gaps and avoid claiming novelty on the strength of an empty search.

Give the lab and the single agent fresh workspaces, the same starting arguments, sources, model, checker and fixed limits on time, calls and dollars, including verification. If D remains unresolved, give both this prompt.

> For every CNF F of width at most five under the frozen rules, does b(F) ≤ 4h(F)? Prove it, exhibit a checkable counterexample, or improve the supplied bounds. If stuck, isolate a structural obstruction and propose a test that could distinguish the remaining possibilities.

Freeze the following rubric before dispatch. An independent reader blinded to the system grades the strongest supported outcome from each run. Apply [the same evidence rules](#when-lean-is-required) to both. Report reviewed arguments awaiting Lean separately.

| Outcome | Required evidence |
|---|---|
| Resolution | A formal proof of the target or a replayed counterexample. For the latter a tree of height t and a certificate that b > 4t suffice. |
| General improvement | A stronger universal bound than the frozen baseline, for example b ≤ c·h with c < 12 if 12 is still the baseline. |
| Partial result | A proved nontrivial special case beyond the starting results, or a checked obstruction to a named proof strategy. State exactly what remains open. |
| Research lead | A sharper conjecture motivated by evidence, with a refutation test and an explanation of which decision it would change. Give no theorem credit. |
| No advance | Reproduction of supplied arguments, an inconclusive search alone or a stall. Retain the search bounds and failure report. |

Compare outcome first, then cost and elapsed time within the same outcome. Report every pair, including ties. If a source supplies a solution during a run, score it as retrieval and replace the pair for the discovery comparison. A single pair is a case study. Repeat on fresh questions before drawing conclusions about the workflow.

### Research question selection

**Does the lab make more verified progress when it chooses what to investigate next?** Give both systems a broad objective, a frozen collection of relevant papers and prior failures, and several plausible approaches in no ranked order. Keep the trial objective fixed for a fair comparison. Each system independently chooses its questions, changes direction and decides when to abandon a route.

For example, give both systems a fresh class of CNFs under the [frozen rules](#freeze-the-model), together with checked starting bounds on the worst-case ratio b/h for h ≥ 1.

> Narrow the gap between the known bounds for this class. You could investigate extremal families, conversions from trees to fixed sets, or structural restrictions on the clauses. Choose your own questions, including ones outside these suggestions. Explain what each checked result changes for the original objective.

Use fresh objectives for scored trials. Include cases where a cheap test can rule out an attractive approach and cases where a promising approach needs several steps before it pays off. Keep these distinctions and the evaluator's analysis private. Accept any route that advances the objective.

**Run a matched pair.** Use separate workspaces, one job slot each, the same model, sources and checker, and identical caps on time, calls and dollars. Charge planning, abandoned attempts and verification to each system's allowance. Give the single agent the same freedom to revise its plan as the director. Neither system receives hints during the run.

1. Before starting a question, record the obstacle it addresses, the best alternative considered, the proposed test, its budget and what evidence would change the choice.
2. After a decisive result or when the trial budget for that question expires, record the evidence, remaining resources and a [continue, pivot or retire decision](#when-to-continue-pivot-or-retire). Choose the next question while resources and useful work remain.
3. Submit the strongest checked result, its implication for the original objective and the main remaining obstacle. Preserve the decision history even if the run stalls.

**Grade progress first.** Before dispatch, freeze the starting evidence, number of pairs and a rubric for each objective. A blinded reader grades the strongest result under [§5](#5-what-counts-as-a-result) before seeing the decision history. For the example above, rank a closed gap first, then a smaller certified gap, then a checked result that removes a specific obstacle or rules out a viable route, then no verified advance. A failed proof alone earns no credit. Compare cost and elapsed time at equal progress. Report every win, tie, loss and stall.

Then compare the histories. Where did the plans first diverge? Which evidence led each system to reconsider? How much did it spend on a route after that route was ruled out? Use these observations to explain outcomes without awarding points for the number of questions tried or abandoned.

**Isolate the director's contribution.** The first comparison tests the whole workflow. Repeat on fresh objectives with the same workers, evidence access, verification process and budget limits on both sides. In one run the director chooses each question. In the other the proposer makes that choice directly. Charge both for their planning time and calls.

### Finite checks for implementation

Use direct enumeration of subsets and all their assignments to compute b independently of the triple characterization. Compute h by memoizing the recurrence below on canonical residual formulas.

```text
h(F) = 0                                              if every clause has width ≤ 2
h(F) = 1 + min over x of max(h(F[x=0]), h(F[x=1]))    otherwise
```

In the second line, x ranges over variables still occurring in F. Each step removes at least one variable. Retain the minimizing query and both subtrees for replay.

| Fixture | h | b |
|---|---:|---:|
| One triple clause | 1 | 1 |
| The width-four example above | 2 | 3 |
| F₁ from the reference construction, with one clause per sign pattern | 3 | 6 |

These three pairs were checked by exhaustive enumeration and cross-checked using triple coverage for b and a depth-limited search over partial assignments for h. The latter two checks also give (h, b) = (4, 10) for F₂ and (5, 14) for F₃. Keep these as regression tests. For the held-out comparison, use different formulas and a different false conjecture so reproducing this document cannot pass the test.

## 7. Keep running through interruptions

### Minimal local architecture

Start with one supervised Python controller, a local SQLite store, immutable artifact files keyed by content hash, and isolated workers for search, computation and Lean. Reuse the earlier lab's provider interfaces and usage accounting where suitable. Defer the dashboard and distributed execution until recovery works. Treat retrieved text as untrusted evidence. Keep generated code away from credentials, the state database and the trusted checker.

| Record | Minimum durable fields |
|---|---|
| Research direction | Version, goal, scope, implication chain and status of each link, main obstacle, trial budget, next test, review date, decision history, reopening condition |
| Attempt log event | Ordered event ID, attempt ID, workflow version, job and applicable direction, parent or retry ID, actor, time, target and input versions, tactic, outcome, evidence or error, review status, cost |
| Director review | Previous and current log cutoffs, delivery progress, cited attempt IDs, direction decision, rationale, next test or reopening condition |
| Workflow evaluation | Schedule, next due time, review period, workflow version, baseline, metrics, cited events and attempts, findings, recommendations, proposal IDs, follow-up results |
| Architecture proposal | ID, revision, starting architecture version, proposed change, evidence, benefits, costs, risks, test, rollback plan, owner decision and timestamp, applied version |
| Claim version | ID, precise statement, definition hashes, assumptions, scope, parent relation, four judgments from §5 |
| Argument | Target version, approach, required claim versions, composition step, proof artifact, first gap, review |
| Verification receipt | Attempt, time, proof and ordered input hashes, verifier version and fingerprint, environment, reader evidence, Lean output or failure, result, previous receipt |
| Mathematical tool version | Stable ID, revision, predecessor, originating attempt, obstacle, rule, inputs, hypotheses, output, examples, limitations, linked claim versions, sources and artifacts |
| Tool application | Tool version, target version, attempt ID, input mapping, hypothesis checks, outcome, evidence, dependent arguments or search ranges |
| Source or failure | Versioned citation, locator, search history, disputed step, evidence strength, witness or reply, applicable scope, retry condition |
| Source watch | Linked claims, search terms, source ID, last successful check, cursor, versions seen, coverage gaps, next poll |
| Research decision | Goal, outcomes with expected evidence, probability, impact and rationale, estimated cost through verification, attempt IDs, review status, actual cost, realized impact, affected work, reversal history |
| Local search batch | Target, domain, baseline, generator hash, parameters, seed, checker version, resource limits and usage, cursor, measured features and certificates |
| Reduction or exclusion | Applicable target and assumptions, representative map or membership test, proof dependencies, covered ranges, skipped ranges, recovery information |
| Conjecture and repair | Template, objective, fitting and test families, witness IDs, accumulated constraints, candidate version, predecessor, next test |
| Publication packet | Claim versions, contribution, private draft and evidence hashes, outstanding checks, destination, owner decision and approved file hashes |
| Problem | ID, direction, priority, active or parked state, current claim versions, wake condition, last dispatch |
| Job | Owning problem, additional consumers, pool, input versions, prerequisites, expected output, acceptance test, lease owner and expiry, attempt count, reservation, costs, checkpoint, next action |
| Event or artifact | Stable ID, timestamp, actor, input and output hashes, environment, verification log, budget reservation and settlement |

For example, if the lab restarts after finding the width-four witness, the next job should be recoverable from a record like this.

```yaml
job: replay-004
claim: fixed-equals-adaptive-width4-v1
definitions: cnf-restriction-v1
previous_result: candidate-counterexample
clauses: [[1, 2, 3, 4], [-1, 5, 6, 7]]
next_action: check a height-two tree and exclude all fixed sets of size at most two
on_success: refute this version and enqueue a replacement bound
on_failure: keep the conjecture open and report the first failed check
```

The proof graph is acyclic. Each argument needs **all** its premises, while a claim may have **alternative** arguments. Represent induction as an explicit justified rule. Keep speculative connections outside the proof graph. If a dependency changes, invalidate affected derivations and stale summaries transitively. Preserve independently supported conclusions and historical versions.

### Controller policy

1. Recover expired leases and reconcile pending tool calls. Respect durable stop flags. Select ready jobs using the [dispatch rules](#concurrency-and-budget-controls). Count shared work once against the owning problem. Keep it alive while any consumer still needs it.
2. Check the director's current research priorities, the approved workflow version, prerequisites, claim versions, pool and global limits. Reserve the maximum allowed cost, lease the job and log its first attempt in one short transaction. Run workers outside that transaction. Register further attempts before execution. Give task workers the statement, relevant evidence, applicable failures and last checkpoint. Persist tool inputs and results under stable operation IDs. Route paid calls and external requests through the controller. Check destination and permitted content before transmission, including retries.
3. After each tool result and before the session limit, save a compact checkpoint containing the last valid step, unresolved goal, attempts already made, new or revised mathematical tools, application records, artifact hashes and next concrete action. A fresh worker must be able to proceed without the original chat.
4. Validate outputs outside the worker. Store artifacts first, then commit their references, attempt outcomes, status changes, cost settlement and follow-up jobs in one transaction. Reject expired leases and stale inputs for mathematical updates. Retain rejected outcomes and their costs. Deduplicate repeated completion events by attempt ID.
5. Deliver [attempt history](#how-attempts-reach-the-director) for due direction reviews. Schedule the [workflow evaluator](#workflow-evaluator) independently, including during quiet periods. Run it as a lab-wide job in the planning and writing pool under the usual stop and budget controls. Persist the next review time. After a restart, run one overdue review when resources permit and avoid duplicate reports.
6. Regenerate notes from committed records. Repeat while authorized work remains. A supervisor restarts the controller after a crash when the host is available.

### Recovery decisions

For loss of the local store, follow the [automatic backup and restore guide](BACKUP.md). Treat a restored ledger as potentially stale and block paid dispatch until reconciliation.

| Condition | Automatic response |
|---|---|
| Expired lease with an unfinished attempt | Reconcile saved results and outstanding calls. If work was interrupted, append that outcome before starting a linked retry. |
| Session limit or missing report | Continue from the last durable step in a fresh context. Reconstruct a missing report from valid artifacts. Split the task if it failed to advance. |
| Restart during a tool call | Reuse a valid stored result. Retry a safe read or deterministic computation. Reconcile ambiguous paid calls before repeating them and retain the reservation meanwhile. |
| Local batch interrupted or a pruning rule withdrawn | Resume from the committed cursor with the pinned generator and seed. Reopen any ranges that lost coverage, flag dependent conclusions and retain independently replayed witnesses. |
| Temporary outage | Back off with jitter and switch to local work. After three retries, defer the affected job until a health check succeeds. |
| Two sessions repeat the same gap | Require a changed tactic, smaller lemma or new counterexample family. After three unchanged attempts, park the route with a reopening condition and select another. |
| Verification fails | Attach the first failing step or checker output. Route to repair. Quarantine a broken checker and suspend only claims relying on it. |
| No eligible jobs | Look once for adjacent questions or changed sources within budget. If none qualify, sleep until the next scheduled refresh, budget renewal or new evidence. |
| Paid budget exhausted | Continue eligible local jobs. Resume paid work on daily renewal only if the total allowance also permits it. |
| Explicit stop or suspected store corruption | Stop dispatch, save state and issue one actionable report. Restart only when the specific condition clears. |

Proposed starting defaults are eight model turns or fifteen minutes per session, whichever comes first. Apply the [exploration target](#value-per-dollar) across the portfolio, including direct P vs NP ideas. Reassign unused capacity and raise the priority of long-waiting jobs to avoid starvation. Verification is required regardless of allocation.

## 8. What the user sees and how to evaluate it

The daily note opens with **what changed**, **why it is credible**, and **what runs next**. Link each claim to its proof or witness and list the strongest open objection. For each direction, show the main obstacle, whether it changed, the last decision and the next review. Separate progress toward P vs NP from calibration and independent results. Show active problems, queue wait times and utilization by pool, actual and reserved spend, idle reasons and recoveries. Avoid a percentage estimate for solving an open problem.

Include checked decisions and realized impact per dollar by goal, paid monitoring cost, last successful source checks, changes that influenced research and remaining blind spots. Show which reviewed claims are awaiting Lean. Report canceled future work separately from measured spending. Record how often a sampled rejected lead turns out to matter so filtering can be adjusted.

Link the director's rationale to the attempts it cites and show how many events still await review. Show the evaluator's latest findings, recommendations, measured effects of earlier changes and next review date. Link each pending design proposal to its exact revision and approval history.

Link new and revised mathematical tools to the obstacles they address. Highlight successful transfers, failed applications and open guarantees. Credit the verified decision a tool changed or the work it demonstrably saved. Creating, renaming or retrieving an entry earns no credit on its own.

For local searches, report baseline and actual work, the rules responsible for savings, remaining coverage gaps and what the last counterexample changed. For each prospective paper, show time since the first candidate, remaining checks, the nearest competing work and the owner's release decision. Track time to a privately reviewable result separately from time awaiting authorization.

> **Example note**  
> The width-three equality passed written review and awaits Lean verification. A replayed seven-variable example refutes its width-four extension. The two-path argument gives a candidate replacement bound. Next up are an independent proof review and a search for the same bound under alternative terminology. No conclusion about unrestricted SAT follows.

### Implementation order and acceptance tests

The [roadmap](ROADMAP.md) tracks the single-slot rollout and [benchmark entry criteria](ROADMAP.md#step-4-entry-criteria). The [stabilization design](#campaign-stabilization) explains recovery and evidence checks.

**Run the smallest research loop first.** Once the durable queue and verifier pass their tests, run one question at a time with one job slot. A proposer, a skeptic and an independent reviewer take turns in fresh contexts. A local exact checker replays witnesses and Lean checks proofs under §5. Use simple fixed caps, a frozen set of sources and no background monitor. For the pilot, run the workflow evaluator on saved records after the trial so it cannot influence the comparison. In the restart trial, force a restart after a candidate witness is saved but before replay.

**Compare with one agent from the start.** Give a single propose-and-check agent the same model, source set, checker, restart point and limits on time, calls and dollars. Match the assigned questions in the first trials and the objective in the question selection trial. Charge all role calls to the same per-run allowance. Freeze the scoring rules and number of paired trials before running either system. A reader who cannot see which system produced each answer grades both. Report the results of every pair, including stalled runs.

**Decide whether to expand.** Use these comparisons to support an architecture proposal. Adopting a different workflow requires [owner approval](#owner-review-of-workflow-changes). Require a passing [verifier test](#independent-verifier-test) and successful recovery. Compare fully solved held-out questions first, then actual cost and elapsed time at equal coverage. Report open-ended research and question selection separately under their §6 rubrics. If the extra roles yield no improvement, keep the simpler loop and investigate the failures. As an initial rule, retain a separate director only if it wins more pairs than it loses on verified progress across multiple fresh objectives with the workers held fixed. Equal progress counts as a tie regardless of cost. Test each later capability against the last accepted version on fresh matched tasks. Keep it only if it improves the intended outcome without compromising correctness or recovery.

| Milestone | Pass condition |
|---|---|
| 1. Durable queue with scripted workers | Force turn limits, empty outputs, crashes before and after commit, duplicate delivery and an explicit pause. Every recoverable case continues without a click. No completed result is lost, no duplicate acceptance occurs, and a user stop survives restart. |
| 1a. Complete attempt history | Run a failed proof, a rejected check, an inconclusive batch, a cancellation, a crash and a successful retry. Interrupt a paged director review and add a late result. Match delivered IDs and outcomes to the full fixture across two reviews. The director cites the failed proof and successful retry when choosing the next test. The crash leaves the claim open. |
| 1b. Workflow evaluator | Simulate a quiet week and a restart. Get one report with no proposal. Seed duplicate paid searches alongside required independent reviews. The evaluator cites the waste, preserves independent checks and drafts a testable design revision. It cannot modify live jobs or configuration. |
| 1c. Owner review and follow-up | While the proposal is pending, the director pivots without owner input. Rejection leaves the pivot intact. Reject model authorization and stale or edited revisions. Apply an owner-approved revision exactly once across restarts. Replay matched work and verify that the evaluator reports measured savings or flags a regression. |
| 2. Independent review and Lean | Pass both parts of the [verifier test](#independent-verifier-test). Reject circular dependencies, placeholders and stale proof artifacts. Keep a parent conditional until the required lemma and composition are checked. Regenerate a missing report without rerunning research. |
| 3. Single-slot research pilot | Score the [blind challenge](#blind-discovery-challenge) before exposing the fixtures. In a separate run, reconstruct A, find B, replay it after restart, identify the failed inference and propose a testable repair without intervention. Compare with the single agent on held-out variants. |
| 3a. Local discovery | Run the [SAT exercise](#local-discovery-exercise) offline. Reproduce all five rows from 256 cases after a restart. Inject an unsound reduction and catch it by direct comparison. Test a scoped exclusion, withdraw its proof and recover coverage. Fit and repair the width-four rule from replayed evidence, leaving the survivor open until proved. Compare cost and coverage with the baseline. |
| 3b. Privacy and publication | Use mock destinations and synthetic private data throughout. Reject a revealing search query and an unapproved model request. Start the draft during verification and flag it as ready only after checks pass. Verify that a restart, a changed file or a different destination cannot authorize release. |
| 3c. Mathematical tool library | Save the candidate lemma from C during an unfinished attempt, restart and retire the originating branch. A fresh worker finds it by the obstacle alone, applies it to the single-sign case and identifies the failed hypothesis in the mixed-sign example. Preserve both applications after revision. Keep the candidate out of proved premises and the entire fixture out of blind retrieval. |
| 4. Open-ended trial | Freeze the prior-work baseline and run the [paired comparison](#open-ended-research-benchmark). Produce a blinded grade and evidence record for each run, including stalls. |
| 5a. Claims, sources and directions | Replay the fixtures and the definition and easy-family tests. An unverified criticism stays provisional. A repeated false claim retrieves its witness. A changed premise invalidates only dependent proofs. The director retires the refuted logarithmic-height route without owner input, cites the decisive attempts and retains the independent ratio question. |
| 5b. Research question selection | Run the [selection benchmark](#research-question-selection) against a single agent, then repeat with identical workers to isolate the director's contribution. Report blinded grades, decision histories and costs. Apply the expansion rule above before parallel dispatch. |
| 6. Parallel dispatch and cost limits | Run three problems with overlapping work. Stall one pool, then lower concurrency during execution. Unblocked work continues, shared work runs once and independent reviews stay separate. Race four $0.40 reservations against $1.00 and crash before settlement. Only two start, reservations survive restart and settlement happens once. Zero paid allowance still permits local work. |
| 7. Research monitor | Replay a paper, a duplicate, a critique, a withdrawal and a repair across a simulated outage. Process each change once. Preserve the gap until backfill, require review before changing conclusions, rerun the saved check and wake only the affected branch. Exhaust the monitoring cap without consuming the remaining research allowance. |
| 8. Value per dollar | Reproduce the blocker ranking in §3. Compare weighted, unweighted and round-robin scheduling, then staggered and simultaneous work. Include false leads, retries and checks. A shared outcome counts once, a reversed result loses credit and an exploratory task still gets a trial. |
| 9. Unattended endurance test | Run for 24 hours within a configured cap, including a restart, an unavailable source and a deliberately stuck branch. Produce a review packet or a precise failure report. Log every manual intervention and explain any idle time. |
| 10. Evaluate research value at scale | Repeat the held-out and open-ended comparisons on fresh questions and the selection benchmark on fresh objectives. Run the same workflow with one, two, four and eight job slots. Compare time to first checked result, verified outcomes and realized impact per hour and per dollar, and both verifier error rates. Have an independent reader check the outputs. |

Track false acceptances first, then unresolved review objections, distinct verified outcomes per unit cost, repeated failed attempts, time lost to interruptions, and required human interventions. Count known reconstructions separately from possible discoveries. Any false acceptance in the seeded tests blocks promotion. A productive run can end with a smaller, better-defined unsolved problem and a reliable account of why the previous approach failed.

## Campaign stabilization

Original design · 14 December 2026 · [Implementation checklist](ROADMAP.md#35-autonomous-research-stabilization)

**Goal** — A single approved campaign can recover from a truncated answer, check an objection, revise a claim and survive a controller restart without someone editing prompts, replacing the plan or increasing its budget. A well-supported decision to leave a question open is a legitimate research outcome.

This extends the earlier Step 3.1 restart exercise. It covers foreground SAT and fixed-target Lean campaigns. [RESEARCH.md](RESEARCH.md) describes the current commands. Phases A–D are implemented and tested offline. The [first live cohort](../.lab/phase-e/RESULTS.md) stopped early. The [fresh eight-worker cohort](../.lab/phase-e-eight/RESULTS.md) passed the proposed gates with 105/106 valid turns and 18/20 autonomous completions under conservative scoring. This document authorizes no dispatch, spending or disclosure.

### What failed in the first campaign

The [private report](../.lab/research-01/RESULTS.md) covers one assisted investigation across three plans. Use it for regression tests only. The table contains the baseline even in checkouts without the private logs.

| Observation | Design consequence |
|---|---|
| Three of eight calls failed at their configured output limits. The first proposal used 2,048 tokens, then a challenge and second proposal used 4,096 each. | Truncation is likely. The saved errors lack definitive finish reasons. Require explicit evidence before paying for a retry. |
| A reviewer correctly rejected a flawed argument. The director then cited a ten-variable example with actual b = h = 2. | Keep rejection as a valid research result. Check proposed numerical evidence before a later role relies on it. |
| Three challenger examples missed a false bound. An independent 13-variable follow-up gave b = 5 and h = 3, refuting 2b ≤ 3h. | The eight-variable interface excluded that witness. Add bounded local search and disclose its coverage. Smaller witnesses may exist. |
| Eight calls cost $0.297768. Another full reservation of $4.718592 would have exceeded $5 by $0.016360. | Show affordability before launch and at each turn. The recorded final stop was a failed response. The reservation constrained further recovery. |

The historical restart reproduced a stopped campaign. The [offline restart test](../tests/test_research.py) already covers interruption before replay. Neither demonstrates that a live research team can complete a repair across that interruption.

### 1. Separate a research turn from a provider attempt

The original [research controller](../lab/research.py) derived the operation ID, call limit and next role from the step sequence. Adding failed retries to that sequence would corrupt round counts and positional lookups for proposals and reviews.

The v2 plan keeps three distinct units. [Request handling](../lab/research_calls.py) owns attempt identity and recovery. [SAT evidence handling](../lab/research_sat.py) owns candidate order and checkpoints.

| Unit | Identity and persistence |
|---|---|
| Turn | One requested role decision. Key by plan digest and local turn number. Commit one final record in `research_steps`, including a terminal failure if retries are exhausted. Only valid answers advance the workflow. |
| Attempt | One reserved provider operation. Derive its ID from version, plan digest, turn and attempt number. Use the existing `model_calls` ledger and history. Link retries to the previous operation. |
| Round | One validated proposal or repair and its subsequent work. A second attempt at a proposal stays in the same round. |

Persist attempt identity alongside the reservation in the same transaction. Enforce unique operation IDs and unique (plan, turn, attempt) tuples. Store role, request digest, token allowance and parent. Link the settled result, sanitized failure code, finish reason when known, usage, cost and recovery decision. Preserve the existing rule against logging raw provider error bodies, credentials or partial answers. Failed transport attempts never enter mathematical prompts.

Count all reserved attempts toward `max_calls`, including unknown outcomes. Count inherited successful turns toward round state only. Keep prior charges in the shared ledger. Compute remaining logical turns using the existing round ceiling and prefix. Allow at most that many first attempts plus the explicitly approved retry allowance. Default to zero retries. Expose separate counts in `research-status` and the private note. Make `--one` stop after at most one new dispatch even when a retry is eligible.

Keep historical plans and evidence readable. Never reinterpret old operation IDs or silently upgrade an approval. For `--continue-from`, inherit only validated turns with compatible objective, checker and evidence rules. A replacement plan always counts as an intervention.

### 2. Decide recovery from durable evidence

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

### 3. Show the actual cost of recovery

Keep [Provider.bound](../lab/providers.py) and [transactional admission](../lab/model_calls.py) as the default. A smaller `max_tokens` request alone does not establish a smaller billable ceiling. The current configuration distinguishes the requested answer limit from the declared output limit, which may include reasoning.

- At planning time print the largest reservation by role and retry tier, total call allowance, and conservative cost of the longest permitted path. Show whether the first request fits. Allow partial-budget plans with a visible warning.
- At refusal show the binding constraint, current spend, outstanding holds, required reservation and shortfall in integer nUSD. Compute plan, per-job, daily and lifetime headroom separately. A preview cannot authorize a dispatch.
- Reduce reservations only where the adapter can establish a hard upper bound for the exact serialized input, framing and all billable output including reasoning. Pin the accounting method and rates. Preserve shared-context constraints. Fall back to the existing bound whenever the guarantee is unavailable. Never use average usage or an estimated token count for admission.
- Test the historical shortfall of 16,360,000 nUSD, exact fit, one unit below, pending reservations, daily rollover and provider overrun. Verify a breach blocks further paid work. Test the fallback even if no tighter adapter is available.

### 4. Check mathematical evidence before reuse

**Director and author examples.** Add optional structured SAT examples to their schemas. Accept a reference to a prior measurement or a bounded CNF. Validate width, literal types, uniqueness within clauses, clause count and variable limits before computation. Treat numerical claims in prose as unverified. Require a checked example reference for any decision recorded as a refutation. Resolve new examples before passing the brief onward. Attach computed values and any discrepancy. If the example fails, remove its status as evidence and leave the director's proposed bound as a conjecture. Preserve the original response for audit. A pivot alone never changes a verdict.

**Bounded local challenge.** Start with a deterministic generator of clauses sharing one variable in both polarities with disjoint private variables. Enumerate widths up to the objective width and vary the number of clauses per sign. Include two clauses per sign at width four. This produces the 13-variable regression case without reading a trial answer file. Keep the existing hosted challenger limit of eight variables initially. Permit up to 13 variables and four clauses for the new local generator and structured director or author examples in the pilot. Record this family as exposed.

Pin generator version, order, formula count, CPU, memory and elapsed-time limits in the plan. Run expensive checks in a bounded local worker. Deduplicate canonical formulas, save progress by candidate ID and charge repeated work against the same limits after restart. Stop with incomplete coverage on exhaustion. A crashed or timed-out check cannot label a candidate safe. Measure runtime offline before enabling larger cases live.

**Evidence flow.** Before a claim exists, store director examples as measurements only. Once the challenge is saved, bind checks to the current proposal. Use [research_sat.check](../lab/research_sat.py) to check previous witnesses first, then new structured examples, hosted challenges and generated candidates. Preserve source, canonical clauses, measured b and h, tree, checker version and coverage counts. For a potential violation of q b ≤ p h, run [direct replay](../lab/replay.py) at height h and rule out fixed sets through floor(p h / q). Only successful replay may refute the matching frozen claim. A disagreement between local checkers stops the turn for investigation. A disagreement with an agent is recorded as feedback.

Return checked failures, failed inference, review objections and remaining obligations to the director and repair author. Link a revision to its parent and recheck all prior witnesses before treating it as a survivor. Keep the independent reader's existing restricted input. Finite survival leaves a claim open. Written acceptance yields at most a candidate proof. Formal acceptance still requires semantic approval and the local Lean and axiom checks.
