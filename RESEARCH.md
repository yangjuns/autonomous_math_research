# Autonomous research campaigns

A campaign runs one question in the foreground. It has two independent stopping limits, a maximum number of calls and a monetary cap. The lab also enforces the shared root budget, pause control and a single model slot by default. The Phase E harness can reserve up to eight slots for independent campaigns in one frozen cohort. No local model runs. The scripted pilot, blind verification trials and benchmark are separate.

## Pick an objective

[research.sat.json](research.sat.json) is a complete width-four example. SAT objectives have exactly three fields.

```json
{"kind":"sat","width":4,"question":"Find a small universal upper bound on b as a multiple of h. Test each proposed factor against adversarial examples."}
```

The width can be 3 through 6. The controller includes the exact restriction rules in the plan. The author chooses integers between 1 and 100 with q ≤ p and proposes q b ≤ p h. The challenger supplies up to three CNFs, each with at most twelve nonempty clauses over variables 1 through 8. The controller validates the width and literals, measures the minimum query height h and fixed set size b, and retests earlier measured examples on every revision. It stops testing at the first checked counterexample.

To refute the bound, direct replay checks the tree on the original clauses and rules out fixed sets through floor(p h / q) by enumerating assignments. The old claim, tree and failure stay available when the director requests a repair. A new round gets its own claim. A written review can yield a candidate proof only. Passing small tests establishes no universal bound. The lab cannot yet formalize a general SAT argument automatically.

The other objective format supplies a trusted, closed Lean 4.19 Init proposition.

```json
{"kind":"formal","statement":"Addition of natural numbers is commutative.","lean":"∀ a b : Nat, a + b = b + a"}
```

Use a vetted target as for [manual submissions](README.md#lean-submissions). The author supplies a restricted proof term. The independent reader compares only the English and Lean statements. Rejection or abstention stops the campaign for review. On acceptance, the controller creates an attestation bound to the exact target and reviewer operation. The [formal verifier](VERIFIER.md) checks the term locally. A failed term returns to the director with diagnostics. An accepted proof ends the campaign and can be reverified later. The current claim graph is authoritative if a later check suspends the proof.

## Plan and inspect

Use a fresh private root for unrelated experiments. Trials that share an allowance must use the same root. This example grants zero spending.

```sh
ROOT=.lab/campaign
python3 -m lab --root "$ROOT" research-plan research.sat.json reviewer.gemini.json \
  --rounds 2 --cap-nusd 0
```

A plan pins the absolute root, controller code, objective, providers, verifier fingerprint for formal targets, round and call limits and lifetime spending allowance. Inspect the printed JSON, particularly the destinations and disclosure. Changing inputs requires inspecting a new digest. One dollar is 1,000,000,000 nUSD. Check [provider configuration and spending controls](README.md#hosted-calls-and-spending) before dispatch. Set the approved amount both in the plan and within the root's budget.json limits. The smaller available allowance controls each call. A call must fit at its full declared reservation before actual usage can settle.

- Set `--rounds` from 1 to 12. Each proposal or repair uses a round. The call ceiling covers an opening director, up to four turns per round including a follow-up director, and any approved retry allowance. Use `--max-calls` to lower the total across first attempts and retries.
- Use `--reader FILE` to select a separate hosted provider configuration for independent review. Otherwise all roles use the same model in distinct stateless requests. This isolates context while retaining potential shared model biases.
- An optional `--brief FILE` pins a previously inspected opening director answer and skips the opening call. Supply only the answer object with action `propose` and nonempty question, test, alternative and rationale strings. The plan discloses this brief to the research agents. It does not import any earlier verdict. Count prior charges and calls when setting remaining allowances.
- With `--continue-from FAILED_PLAN`, a new plan pins the saved successful turns preceding a failed response and starts at the missing role. Use the same root, objective, round count, opening brief, formal checker and SAT evidence policy, including the local search setting. Historical v1 plans remain readable through `research-status`. They cannot authorize v2 dispatch or continuation. Inspect the inherited records and the new provider settings before approval. New call and plan spending limits apply to additional turns. Prior charges stay in the shared ledger. This option does not reopen a completed plan.
- Gemini 4 Carbon research requests use [low reasoning effort](https://ai.google.dev/gemini-api/docs/openai#thinking). Leave room in max_tokens for both reasoning and the JSON answer. Calibration requests keep their own settings.

For Gemini 4 Carbon the controller uses the [shared context window](https://ai.google.dev/gemini-api/docs/thinking#token-limits) of 1,048,576 tokens for input, reasoning and answer combined. At the rates in reviewer.gemini.json, the worst case fills the expensive output allowance first, leaving 1,015,808 input tokens after 32,768 output tokens. The reservation is $4.718592. Usage beyond any declared or combined ceiling blocks further paid dispatch. Other providers retain separate input and output reservations.

## Configure recovery and local SAT search

Defaults keep the provider's configured token request, zero retries and no generated SAT cases. To preview the [Step 3.5](STABILIZATION.md) profile without dispatching or authorizing spending, run

```sh
python3 -m lab --root "$ROOT" research-plan research.sat.json reviewer.gemini.json \
  --rounds 2 --cap-nusd 0 --max-retries 2 \
  --role-tokens research.tokens.json --local-search
```

The [sample profile](research.tokens.json) requests 8,192 tokens for proposals and repairs and 4,096 for other roles. A partial JSON mapping can override individual roles. The controller validates every tier against the role's provider, including a separate reader. `--max-retries` accepts 0, 1 or 2 extra attempts across the entire campaign. A turn can retry once, doubling its token request and keeping the same prompt. Only an explicit `length` finish with a settled, known cost and valid lease qualifies. Each retry has its own reservation, operation ID and charge. No partial answer enters later prompts.

Inspect `recovery` for the token schedule and full reservation per tier. `worst_case_nusd` uses the largest reservation times the call ceiling. The advisory `budget_preview` shows first-call affordability, headroom by limit and a warning when the full path may exceed the budget. Balances are outside the digest. The controller rechecks them transactionally before every new call. Lowering requested tokens alone does not reduce the billable ceiling.

**Checked SAT examples.** Directors and authors can submit up to three examples as CNFs, prior campaign measurement IDs or objects with `clauses`, `b` and `h`. New structured CNFs allow up to four clauses and variables 1 through 13. Computed values and discrepancies go to subsequent decision makers. Prose alone never refutes a claim. The hosted challenger retains the original eight-variable format.

**Local search.** For SAT only, `--local-search` adds a deterministic family of formulas with a shared variable in both polarities and disjoint private variables. It includes the exposed width-four regression family. Exclude it from blind discovery credit. Prior witnesses are checked first, followed by other measured examples, hosted challenges and generated formulas. The controller deduplicates formulas and stops at the first replayed refutation.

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

A pause blocks new turns. After resume or a process interruption, use the same approved digest. The controller reuses stored responses and never redispatches an unresolved operation. Unknown charges remain reserved until [reconciliation](README.md#hosted-calls-and-spending). Outside approved length recovery, a failed request or invalid response stops the plan with its evidence intact. Further hosted work requires a new plan. A valid mathematical rejection follows the existing research workflow. A cap can stop work mid-round. Inspect research-status and charges before deciding whether to authorize more work. Keep controllers stopped when changing trusted code or backing up the root.


In `research-status`, `steps` counts committed local turns including terminal failures, `inherited` counts successful prior turns, and `calls` counts new reservations including unresolved attempts. Inspect `attempts` for request digests, charges, failure codes and recovery decisions. A budget refusal does not consume an attempt. `last_refusal` keeps the most recent refusal even after a later successful dispatch. Look at `pending`, `next` and `stop` for the current state.

## Phase E live cohort

Use [phase_e.py](phase_e.py) for the Step 3.5 restart experiment. Start with one unscored pilot using the profile above. Keep the pilot and all scored cases under one private root with one shared budget. Supply a JSON array of at least 20 distinct, vetted SAT and formal objectives in run order. Keep answer keys outside that array. The harness pins two rounds, two possible length retries, the supplied token profile, one provider for all roles and local search on SAT cases. It records a digest of its own source, the root limits, the scoring rules and each plan digest. The plans pin the controller, verifier and all request settings.

To inspect without dispatch, set `CAP_NUSD` to the proposed per-campaign limit and run

```sh
python3 phase_e.py --root "$ROOT" freeze questions.json reviewer.gemini.json \
  research.tokens.json --cap-nusd "$CAP_NUSD" > "$ROOT/frozen.json"
```

For independent campaigns, set `--workers` to an integer from 2 through 8 at **freeze** time. One is the default. The digest pins the worker count. Each worker handles one campaign at a time, and the next queued case starts when a worker finishes. Completion order may differ from schedule order. The controller keeps all roles within each plan sequential and enforces an exclusive lock on that plan. Other cohorts, ordinary model calls and background jobs cannot borrow an active cohort's model slots.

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

The private directory `$ROOT/$COHORT/` contains numbered start records, pre-replay checkpoints where reached and final JSON status exports with process IDs, exit codes and timestamps. The harness is single-use. If the outer runner is interrupted, preserve the exports, inspect `research-status` and `charges`, and account for missing reports and interventions in the original denominator. Never replace a failed case with a new plan. Compare checkpoint operation, result, charge and final record, independently replay witnesses and accepted terms, and inspect the director's evidence and open obligations before applying the [scoring rules](STABILIZATION.md#6-proposed-step-4-entry-criteria). An exit code alone cannot establish a successful repair.

## L3 verified progress rate

[progress.py](progress.py) reports the fraction of **all scheduled campaigns** with at least one independently checked advance beyond the starting evidence. Count each campaign once at its strongest level. Report P2+ and L4 alongside L3 to distinguish partial results from resolutions.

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
