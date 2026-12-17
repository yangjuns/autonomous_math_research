# Autonomous research campaigns

A campaign runs one question in the foreground. It has two independent stopping limits, a maximum number of calls and a monetary cap. The lab also enforces the shared root budget, pause control and a single model slot by default. The Phase E harness can reserve up to 32 slots for independent campaigns in one frozen cohort. No local model runs. The scripted pilot, blind verification trials and benchmark are separate.

[Plan a campaign](#plan-and-inspect) · [Run and recover](#run-inspect-and-recover) · [Measure progress](#l3-verified-progress-rate) · [Offline pilot](#offline-pilot-and-lab-operations) · [Owner decisions](#owner-decisions)

## Pick an objective

[research.sat.json](../research.sat.json) is a complete width-four example. SAT objectives have exactly three fields.

```json
{"kind":"sat","width":4,"question":"Find a small universal upper bound on b as a multiple of h. Test each proposed factor against adversarial examples."}
```

The width can be 3 through 6. The controller includes the exact restriction rules in the plan. The author chooses integers between 1 and 100 with q ≤ p and proposes q b ≤ p h. The challenger supplies up to three CNFs, each with at most twelve nonempty clauses over variables 1 through 8. The controller validates the width and literals, measures the minimum query height h and fixed set size b, and retests earlier measured examples on every revision. It stops testing at the first checked counterexample.

To refute the bound, direct replay checks the tree on the original clauses and rules out fixed sets through floor(p h / q) by enumerating assignments. The old claim, tree and failure stay available when the director requests a repair. A new round gets its own claim. A written review can yield a candidate proof only. Passing small tests establishes no universal bound. The lab cannot yet formalize a general SAT argument automatically.

The other objective format supplies a trusted, closed Lean 4.19 Init proposition.

```json
{"kind":"formal","statement":"Addition of natural numbers is commutative.","lean":"∀ a b : Nat, a + b = b + a"}
```

Use a vetted target as for [manual submissions](VERIFIER.md#lean-submissions). The author supplies a restricted proof term. The independent reader compares only the English and Lean statements. Rejection or abstention stops the campaign for review. On acceptance, the controller creates an attestation bound to the exact target and reviewer operation. The [formal verifier](VERIFIER.md) checks the term locally. A failed term returns to the director with diagnostics. An accepted proof ends the campaign and can be reverified later. The current claim graph is authoritative if a later check suspends the proof.

## Plan and inspect

Use a fresh private root for unrelated experiments. Trials that share an allowance must use the same root. This example grants zero spending.

```sh
ROOT=.lab/campaign
python3 -m lab --root "$ROOT" research-plan research.sat.json reviewer.gemini.json \
  --rounds 2 --cap-nusd 0
```

A plan pins the absolute root, controller code, objective, providers, verifier fingerprint for formal targets, round and call limits and lifetime spending allowance. Inspect the printed JSON, particularly the destinations and disclosure. Changing inputs requires inspecting a new digest. One dollar is 1,000,000,000 nUSD. Check [provider configuration and spending controls](VERIFIER.md#hosted-calls-and-spending) before dispatch. Set the approved amount both in the plan and within the root's budget.json limits. The smaller available allowance controls each call. A call must fit at its full declared reservation before actual usage can settle.

- Set `--rounds` from 1 to 12. Each proposal or repair uses a round. The call ceiling covers an opening director, up to four turns per round including a follow-up director, and any approved retry allowance. Use `--max-calls` to lower the total across first attempts and retries.
- Use `--reader FILE` to select a separate hosted provider configuration for independent review. Otherwise all roles use the same model in distinct stateless requests. This isolates context while retaining potential shared model biases.
- An optional `--brief FILE` pins a previously inspected opening director answer and skips the opening call. Supply only the answer object with action `propose` and nonempty question, test, alternative and rationale strings. The plan discloses this brief to the research agents. It does not import any earlier verdict. Count prior charges and calls when setting remaining allowances.
- With `--continue-from FAILED_PLAN`, a new plan pins the saved successful turns preceding a failed response and starts at the missing role. Use the same root, objective, round count, opening brief, formal checker and SAT evidence policy, including the local search setting. Historical v1 plans remain readable through `research-status`. They cannot authorize v2 dispatch or continuation. Inspect the inherited records and the new provider settings before approval. New call and plan spending limits apply to additional turns. Prior charges stay in the shared ledger. This option does not reopen a completed plan.
- Gemini 4 Carbon research requests use [low reasoning effort](https://ai.google.dev/gemini-api/docs/openai#thinking). Leave room in max_tokens for both reasoning and the JSON answer. Calibration requests keep their own settings.

For Gemini 4 Carbon the controller uses the [shared context window](https://ai.google.dev/gemini-api/docs/thinking#token-limits) of 1,048,576 tokens for input, reasoning and answer combined. At the rates in reviewer.gemini.json, the worst case fills the expensive output allowance first, leaving 1,015,808 input tokens after 32,768 output tokens. The reservation is $4.718592. Usage beyond any declared or combined ceiling blocks further paid dispatch. Other providers retain separate input and output reservations.

## Configure recovery and local SAT search

Defaults keep the provider's configured token request, zero retries and no generated SAT cases. To preview the [Step 3.5](DESIGN.md#campaign-stabilization) profile without dispatching or authorizing spending, run

```sh
python3 -m lab --root "$ROOT" research-plan research.sat.json reviewer.gemini.json \
  --rounds 2 --cap-nusd 0 --max-retries 2 \
  --role-tokens research.tokens.json --local-search
```

The [sample profile](../research.tokens.json) requests 8,192 tokens for proposals and repairs and 4,096 for other roles. A partial JSON mapping can override individual roles. The controller validates every tier against the role's provider, including a separate reader. `--max-retries` accepts 0, 1 or 2 extra attempts across the entire campaign. A turn can retry once, doubling its token request and keeping the same prompt. Only an explicit `length` finish with a settled, known cost and valid lease qualifies. Each retry has its own reservation, operation ID and charge. No partial answer enters later prompts.

Inspect `recovery` for the token schedule and full reservation per tier. `worst_case_nusd` uses the largest reservation times the call ceiling. The advisory `budget_preview` shows first-call affordability, headroom by limit and a warning when the full path may exceed the budget. Balances are outside the digest. The controller rechecks them transactionally before every new call. Lowering requested tokens alone does not reduce the billable ceiling.

**Checked SAT examples.** Directors and authors can submit up to three examples as CNFs, prior campaign measurement IDs or objects with `clauses`, `b` and `h`. New structured CNFs allow up to four clauses and variables 1 through 13. Computed values and discrepancies go to subsequent decision makers. Prose alone never refutes a claim. The hosted challenger retains the original eight-variable format.

**Local search.** For SAT only, `--local-search` adds a deterministic family of formulas with a shared variable in both polarities and disjoint private variables. It includes the exposed width-four regression family. Exclude it from blind discovery credit. Prior witnesses are checked first, followed by other measured examples, hosted challenges and generated formulas. The controller deduplicates formulas and stops at the first replayed refutation.

For structured two-clause objectives or propositional Lean goals, try the [offline batch solver](LOCAL_SEARCH.md) before planning hosted work. It runs independently of the campaign generator.

**Local close.** For new SAT plans, `--local-close` skips the last director request after the final replayed refutation or independent review. The note links the evidence and marks a surviving universal claim as unproved. This forgoes any new examples the director might have supplied at that point. The flag is part of the approval digest and must match on continuation.

**Repeated checks.** A new plan reuses completed measurements only within that plan. The formula digest, checker and controller are pinned. Each candidate still consumes a slot. The controller checks the current inequality and replays every violation, using the isolated worker for more than eight variables. A new controller digest requires a fresh plan for dispatch. Historical runs remain readable. Step 4 uses a separate frozen controller.

Local measurements compare two fixed-set solvers. Each isolated worker has five CPU seconds, eight wall seconds and 256 MiB of address space. A turn has 144 worker slots. A restart reuses completed candidates and counts interrupted slots against the same limit. Small certificates replay in the controller, larger ones in the isolated worker. A timeout, resource failure or checker disagreement leaves coverage incomplete and stops the turn without a verdict.

## Run, inspect and recover

Use the exact digest from an approved plan. The following commands use the appropriate provider environment variable. To read the provider key from the sibling project instead, append `--research-settings ../research_lab/data/settings.json` to the research command only.

```sh
python3 -m lab --root "$ROOT" research --approve-plan "$PLAN" --one
python3 -m lab --root "$ROOT" research-status "$PLAN"
python3 -m lab --root "$ROOT" research --approve-plan "$PLAN"
python3 -m lab --root "$ROOT" charges
```

The first command makes at most one new provider request. If it ends with `pending` set to `retry`, the next invocation uses the same approved digest and continues the same role. Omit `--one` to run to a stop or resource limit. The offline commands `run`, `serve` and `director` never initiate these hosted turns. Read note.md for links to the role records, costs, claims and evidence. Run `evaluate` after draining work for an offline workflow report.

Each role receives one system message and one JSON input. The director sees all completed turns of this campaign and decides whether to propose, repair, pivot or stop. Authors see its brief and preceding evidence. An optional method proposal goes to the private mathematical library. Unrelated library entries, workspace files and prior campaigns are excluded from agent context. Challengers see the objective and current argument. Reviewers get only the statement pair or the SAT claim and numbered steps. No agent has shell access, payment authority or direct control of claim verdicts.

A pause blocks new turns. After resume or a process interruption, use the same approved digest. The controller reuses stored responses and never redispatches an unresolved operation. Unknown charges remain reserved until [reconciliation](VERIFIER.md#hosted-calls-and-spending). Outside approved length recovery, a failed request or invalid response stops the plan with its evidence intact. Further hosted work requires a new plan. A valid mathematical rejection follows the existing research workflow. A cap can stop work mid-round. Inspect research-status and charges before deciding whether to authorize more work. Keep controllers stopped when changing trusted code or backing up the root.


In `research-status`, `steps` counts committed local turns including terminal failures, `inherited` counts successful prior turns, and `calls` counts new reservations including unresolved attempts. Inspect `attempts` for request digests, charges, failure codes and recovery decisions. A budget refusal does not consume an attempt. `last_refusal` keeps the most recent refusal even after a later successful dispatch. Look at `pending`, `next` and `stop` for the current state.

## Independent parallel questions

[parallel_research.py](../parallel_research.py) sends independent questions in parallel to the explicitly selected provider. Use a dedicated budgeted root. Freeze a UTF-8 notes file, a JSON list of distinct questions and a provider configuration with `python3 parallel_research.py --root "$ROOT" freeze notes.md questions.json provider.json --workers auto`. The command makes no requests. Review the destination, disclosure, full reservation and batch digest. Only `python3 parallel_research.py --root "$ROOT" run --approve-batch "$BATCH"` dispatches. Each answer is unverified. Reopening a batch retains existing results and never resends an unresolved operation.

The independent batch controller supports up to 120 concurrent reservations, subject to the approved budget and per-plan caps. The separate Phase E harness retains its 32-slot limit. HTTP 429 or 503 halves the active limit once per burst, waits for a numeric Retry-After interval or 30 seconds by default, then adds one slot per successful window. HTTP 401, 402 or 403 blocks new admissions for the cohort. Unknown charges remain held. Existing frozen trials and standalone provider scripts retain their own scheduling rules. See the [private queue replay](../.lab/concurrency-trace/README.md) for timing estimates.

## Phase E live cohort

Use [phase_e.py](../phase_e.py) for the Step 3.5 restart experiment. Start with one unscored pilot using the profile above. Keep the pilot and all scored cases under one private root with one shared budget. Supply a JSON array of at least 20 distinct, vetted SAT and formal objectives in run order. Keep answer keys outside that array. The harness pins two rounds, two possible length retries, the supplied token profile, one provider for all roles and local search on SAT cases. It records a digest of its own source, the root limits, the scoring rules and each plan digest. The plans pin the controller, verifier and all request settings.

To inspect without dispatch, set `CAP_NUSD` to the proposed per-campaign limit and run

```sh
python3 phase_e.py --root "$ROOT" freeze questions.json reviewer.gemini.json \
  research.tokens.json --cap-nusd "$CAP_NUSD" > "$ROOT/frozen.json"
```

For independent campaigns, set `--workers` to an integer from 2 through 32 at **freeze** time. One is the default. Use `--workers auto` to bound the count by the available daily and lifetime reservation capacity and the task count. The digest pins the worker count. Each worker handles one campaign at a time, and the next queued case starts when a worker finishes. Completion order may differ from schedule order. The controller keeps all roles within each plan sequential and enforces an exclusive lock on that plan. Other cohorts, ordinary model calls and background jobs cannot borrow an active cohort's model slots.

| Workers | Simultaneous Gemini reservations | Example shared limit | Estimated time for 20 cases |
|---:|---:|---:|---:|
| 1 | $4.718592 | $10 | 20–40 min |
| 2 | $9.437184 | $15 | 11–23 min |
| 3 | $14.155776 | $20 | 8–17 min |
| 4 | $18.874368 | $25 | 6–14 min |
| 6 | $28.311552 | $35 | 5–11 min |
| 8 | $37.748736 | $45 | 4–10 min |

These are planning estimates for a fresh cohort based on six completed live runs, with a mean of about 100 seconds and $0.184 per campaign. Actual provider latency, retries, rate limits, held charges and task difficulty can change both time and cost. The projected usage is about $3.70 for 20 similar cases at any worker count. The example limits allow room for simultaneous reservations and do not grant spending. Keep per-plan and shared caps separate. A worker waits without reserving if a live peer's settlement could restore enough headroom. It rechecks pause, charges and admission before dispatch. A crashed operation retains its hold until reconciliation. Use `python3 -m lab --root "$ROOT" pause` to block new requests and let in-flight requests settle.

Inspect the previews, rules, schedule and each plan under `$ROOT/objects/<plan>`, including destinations, disclosures and reservations. The previews all use the same initial balance. They cannot guarantee that later cases will fit. After approval of the entire set, the following command **makes hosted calls** in order using the provider environment variable or an explicit `--research-settings` file.

```sh
python3 phase_e.py --root "$ROOT" run --approve-cohort "$COHORT"
```

For each SAT case the first controller exits with code 75 immediately before checking the first valid hosted challenge. The harness saves a status snapshot, confirms the settled challenge is pending and starts the ordinary controller in a fresh process with the same digest. The interruption leaves the request and response intact. Formal campaigns run without a scheduled interruption.

The private directory `$ROOT/$COHORT/` contains numbered start records, pre-replay checkpoints where reached and final JSON status exports with process IDs, exit codes and timestamps. The harness is single-use. If the outer runner is interrupted, preserve the exports, inspect `research-status` and `charges`, and account for missing reports and interventions in the original denominator. Never replace a failed case with a new plan. Compare checkpoint operation, result, charge and final record, independently replay witnesses and accepted terms, and inspect the director's evidence and open obligations before applying the [scoring rules](ROADMAP.md#step-4-entry-criteria). An exit code alone cannot establish a successful repair.

## L3 verified progress rate

[progress.py](../progress.py) reports the fraction of **all scheduled campaigns** with at least one independently checked advance beyond the starting evidence. Count each campaign once at its strongest level. Report P2+ and L4 alongside L3 to distinguish partial results from resolutions.

| Grade | Evidence | Counts toward |
|---|---|---|
| P0 | No qualifying advance, including an unproved conjecture or an inconclusive search | Denominator only |
| P1 | An approved intermediate objective, such as a missing lemma, proved in Lean | L3 |
| P2 | A general improvement, including a strictly higher certified lower bound on the best SAT coefficient | L3 and P2+ |
| P3 | Proof of the main target or a counterexample to the exact universal bound under investigation | L3, P2+ and L4 |

Before running fresh plans, have the evaluator document the strongest supported starting evidence and the relevance of each milestone. Keep the rubric private. Save a JSON array like this one, replacing the example IDs with the digests from `research-plan`.

```json
[
  {"plan":"<SAT digest>","baseline":"Known C ≥ 3/2. Decide whether C ≤ 2.","lower":"3/2","refute":"2"},
  {"plan":"<formal digest>","baseline":"The main target remains open. The fixed Lean target is a necessary missing lemma.","on_proof":"P1"}
]
```

For SAT, supply exact rational strings. Omit `refute` when seeking the best coefficient without a specific yes/no target. For a proof, predeclare `on_proof` as P1, P2 or P3 according to its role in the original objective. Register one plan per campaign. Exclude exposed trials and supplied solutions before freezing. The evaluator owns baseline quality, relevance, intervention review and the [blind comparison](DESIGN.md#open-ended-research-benchmark). The script cannot infer these from prose or establish literature novelty.

```sh
COHORT=$(python3 progress.py --root "$ROOT" freeze schedule.json)
# Retain this digest. Run the approved campaigns separately.
python3 progress.py --root "$ROOT" report "$COHORT" > "$ROOT/progress.json"
python3 progress.py --root "$ROOT" report "$COHORT" --markdown > "$ROOT/PROGRESS.md"
```

Freeze stores an immutable schedule and scorer digest and rejects previously attempted plans, continuations and supplied briefs. Reporting uses a read-only database snapshot. Neither command contacts providers. Keep Markdown in the root so evidence links resolve. Pending cases remain in the denominator and suppress final rates. At the prespecified cutoff, use `report "$COHORT" --close` to include any unfinished or blocked cases in the grade. This flag only affects that snapshot. Archive it with the evaluation. Earlier verified work survives a later execution failure. A blocked start with no result scores P0.

The SAT scorer replays a query tree of height at most h and excludes every fixed set smaller than b on the original clauses. This certifies C ≥ b/h. It includes local search and records the source. A finite search cannot certify a universal upper bound. The formal scorer checks the original meaning review, target, verifier receipt and current active proof status. Suspended proofs lose credit. Written ideas and unformalized arguments remain available for separate review.

For a Phase E cohort, pass its existing digest directly to `report`. This produces a **retrospective calibration only**. In the current exercise a replayed refutation of the named starting SAT conjecture earns P1 because the repair remains a separate obligation. A checked fixed Lean target earns P3. The pilot is outside the schedule. These results carry no discovery credit and stay separate from fresh L3 benchmarks.

## Offline pilot and lab operations

Start with the [local setup and scripted pilot](../README.md#run-locally). The following exercises use separate roots from live campaigns.

## Mathematical tool library

Each root has a private [library](DESIGN.md#develop-and-reuse-mathematical-tools). The scripted SAT pilot saves the triple criterion and a way to convert adaptive paths to a fixed set. The proof worker for `fit` looks up that method before attempting the width-four repair. The following standalone trial also works on a fresh root or an older pilot with no saved methods.

```sh
python3 -m lab --root .lab/methods tool-trial
python3 -m lab --root .lab/methods run
python3 -m lab --root .lab/methods tools "paths fixed set"
python3 -m lab --root .lab/methods tools --id cover-triples-by-paths --all-versions
```

If the method is missing, the trial queues a repair job that searches a small family of constant assignments. Two fresh workers retrieve the proposal by obstacle and check all triples of a single-sign clause and a mixed-sign clause. Inspect `note.md` for the transfer and the failed hypothesis. These are calibration examples. Library records cannot prove a claim or authorize pruning. Linked claim verdicts come from the current proof graph.

Use `save-tool FILE` with a JSON object. A draft needs only `id`, `obstacle` and `rule`. For example,

```json
{"id":"shared-root","obstacle":"Bound the union of query paths","rule":"Count the shared root once.","hypotheses":["All paths start at the same internal root."],"inputs":"k paths of length at most h","output":"Union size at most 1 + k(h - 1)"}
```

Use lowercase letters, digits, hyphens and underscores for IDs, starting with a letter or digit. Optional details include `example`, `limits`, `gap`, a `parameters` object and lists of `sources`, frozen `claims` and local `artifacts` hashes. To revise, submit the full entry with the current `version` hash in `predecessor`. An identical entry under the same ID records a rediscovery. Search matches all terms across the ID, obstacle, rule, inputs and output. Old revisions and their applications remain available with `--all-versions`.

Use `apply-tool FILE` to record a transfer. Supply the exact version from `tools`, a current target ID in this root and one check per hypothesis in order. Outcomes are `applied`, `failed` and `inconclusive`. For the trial above, an application of the shared-root example could read

```json
{"version":"REPLACE_WITH_SHARED_ROOT_HASH","target":"transfer-mixed-v1","mapping":"Two paths on the five-literal clause","checks":["Both paths start at the same query."],"outcome":"inconclusive","reason":"The size estimate alone cannot establish triple coverage."}
```

Research workers can return lists named `tools` and `applications` alongside ordinary or unfinished results. The controller supplies the target, attempt and visible versions, then saves both lists with the checkpoint. The director receives links to these records. Ordinary research packets use the obstacle in the job input or claim, with defaults for the scripted SAT questions. Blind and independent jobs receive no library context. Keep held-out trials in separate fresh roots. No model call or code execution is triggered by saving a tool.

## Offline pilot recovery

The [backup and restore guide](BACKUP.md) covers the two-minute user timer, encrypted GCS copies and weekly recovery drills. Check this host with `python3 backup.py status`. Restore into a new, paused tree with `python3 backup.py restore "$HOME/math-recovered"`.

- `pause` blocks new leases. The current worker may finish. Use `resume` then `run` to continue.
- Run drains ready work and exits. Restart it after a controller crash. It waits for an existing lease to expire, up to 15 minutes, then reuses any saved worker result. Each isolated subprocess has a 30-second timeout. The controller never starts a background supervisor.
- Three repeated gaps park a job. After addressing the cause, use `python3 -m lab reopen JOB 'what changed'` and run again. Inspect the checkpoint linked in the note for the failure.
- Integrity errors stop the command. Preserve the root and restore the affected object or database from a verified backup. Back up the entire root with controllers stopped.

## Offline discovery and repair

Start with a fresh private root. The first run supplies the independently replayed counterexample. The next commands freeze the discovery and fitting jobs. Each invocation opens the same durable store.

```sh
python3 -m lab --root .lab/example seed
python3 -m lab --root .lab/example run
python3 -m lab --root .lab/example discover
python3 -m lab --root .lab/example fit
python3 -m lab --root .lab/example step
python3 -m lab --root .lab/example step
python3 -m lab --root .lab/example run
python3 -m lab --root .lab/example evaluate
```

Read the private .lab/example/note.md and follow its JSON links. Existing databases receive the new tables on opening. The detailed attempt history starts with the upgrade. Older queue events remain available.

- The default sign generator enumerates 16 normalized choices per batch. To test an alternative locally generated program in a fresh root, use `discover --generator candidate.py`. Follow the stdin and stdout format in [generator.py](../lab/generator.py). The controller pins the source bytes, rejects out-of-domain cases and duplicates, and checks complete batch coverage before scoring. The generator runs with no lab directory, network, credentials or checker mounted. The separate scorer measures exact costs and stores trees, fixed sets, intersections and occurrences. The limits are per subprocess. Run only programs appropriate for the local sandbox.
- The computation report compares direct enumeration, multiplicity grouping with direct cross-checks and reuse of the exact indexed certificates. Negative savings mean extra work. The CPU and elapsed deltas measure the solver and cache operations. Combined wall and CPU totals also include generation and worker startup. These local measurements exclude development time and any external model costs. The remaining labeled variants are projections. No general reduction is assumed verified.
- The core-pair argument is a candidate. The narrower exclusion API in [discovery.py](../lab/discovery.py) requires the exact arithmetic rule, independent review, Lean acceptance and finite checks of both hypotheses on each input. It only skips the remaining exact optimization. Withdrawing support via `supersede` requeues affected inputs. See the synthetic test in [test_updates.py](../tests/test_updates.py). No real exclusion approval is bundled.
- The width-four fit uses a fixed language, replays the stored failure and tests three fresh families. A surviving fit enters the proof queue. The scripted proof sketch awaits independent review and Lean.

## Director and Workflow Evaluator

The offline pilot director follows a deterministic policy for the SAT questions. `director` reviews the attempt log through a fixed cutoff. Its stored decision links to the delivered records. The autonomous director runs within `research` and sees just its own campaign history. The evaluator has no authority over research choices.

The controller runs the evaluator in a fresh Bubblewrap process using a JSON snapshot and no live database mount. It records the report and any proposal. The evaluator is rule-based. It measures attempts, review waits, failures, recovery, retries, cost and verified throughput. Its current actionable diagnosis covers duplicate charges for identical literature requests. The mock lookup API expects a fingerprint covering the exact query, source versions and access scope. Independent reviews always have separate reservations. The report includes the latest aggregate verifier result when one is available and flags missing evidence otherwise.

- `evaluate` requests an immediate review of a drained lab. `tick` checks the persisted schedule once. Both respect pauses and the occupied slot.
- `run` checks for overdue work after draining the queue and exits. `serve` stays in the foreground and polls every 30 seconds, including quiet periods. No service is installed. Use `interval DAYS` to set the local review cadence, initially seven days.
- The next due time, decisions, proposals and follow-up assessments appear in the private note. A missed period produces a single catch-up report. The controller tracks the evaluator's elapsed time separately.

## Owner decisions

The operator initializes the trust anchor once per lab with `python3 -m lab pin-owner owner-public.pem`. Use the same `--root` for every command on that lab. Keep the Ed25519 private key outside the workspace and worker environments. Protect local access to the controller and database. The signature gate assumes a trusted operator and host.

Read the proposal object linked in the note. Verify its revision hash, baseline, test and change. The only supported deployment enables exact literature lookup sharing in the local simulation. Approval applies that change once. Rejection preserves the current policy. A changed design, controller source, base version or proposal invalidates approval.

For an owner choosing to approve a specific revision, the signing flow is

```sh
python3 -m lab decision-message "$REVISION" approve > decision.json
openssl pkeyutl -sign -inkey "$OWNER_PRIVATE_KEY" -rawin -in decision.json -out decision.sig
python3 -m lab decide "$REVISION" approve decision.sig
```

Use `reject` consistently in both commands for a rejection. Only the owner should sign. No signing key is created by the application. The evaluator checks matched demand and review coverage after deployment. It cannot roll back or apply changes.

## Private review packets

The width-four draft starts before replay. Passing replay makes it available for private review. Literature comparison and independent manuscript review remain open. Publication destinations are mocks. `preview equality-4-v1 mock://reader` emits the exact approval message. Inspect the files by their object hashes before signing. `mock-release equality-4-v1 mock://reader SIGNATURE` checks the signed manifest and records a one-time simulation. Publication commands send no data externally.
