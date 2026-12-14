# Local mathematics lab

The lab runs [autonomous research campaigns](RESEARCH.md) with a hosted director, proposer, challenger, reviewer and repair agent. A local controller checks SAT witnesses and Lean proofs, saves evidence and enforces spending limits. The [design](DESIGN.md) also describes later experiments. The scripted pilot below remains an offline calibration exercise. The optional [backup service](BACKUP.md) runs independently of research.

## Autonomous research

Start by inspecting a plan. This command makes no model calls and grants zero spending.

```sh
python3 -m lab --root .lab/campaign research-plan research.sat.json reviewer.gemini.json --rounds 2 --cap-nusd 0
```

See the [campaign guide](RESEARCH.md) for approval, agent visibility, proof requirements, recovery and the two objective formats. Only `research --approve-plan DIGEST` dispatches research agents. Use `research-status DIGEST` to inspect the saved decisions without credentials. The separate `review` command runs verifier calibration.

## Run locally

Use Linux x86-64 with Python 3.14, curl, OpenSSL 3, prlimit, Bubblewrap and unprivileged user namespaces. The sandbox expects /usr/bin/python3 and a merged /usr filesystem. No Python packages are needed. Lean is installed in this workspace. On a fresh checkout, run `python3 install_lean.py` once for the formal tests. The installer checks the archive against the SHA-256 recorded from the initial download.

```sh
python3 -m unittest -v
python3 -m lab --root .lab/trial seed
python3 -m lab --root .lab/trial run
```

The default root is `.lab`. Use a fresh root for another run. Repeating seed and run in a completed root preserves the existing results. Each root contains lab.db, immutable JSON objects and a regenerated note.md. Use `python3 -m lab report` to rebuild the default note.

For the restart exercise, replace the run command with three invocations of `step`, then invoke `run` in a fresh process. After step three, the candidate is stored and the width-four claim is open. Replay checks every path and every assignment of every fixed set through the stated height. Only this check can refute the pilot claim. The repair remains open. The width-three argument and reviewer notes are scripted examples.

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

## Recovery

The [backup and restore guide](BACKUP.md) covers the two-minute user timer, encrypted GCS copies and weekly recovery drills. Check this host with `python3 backup.py status`. Restore into a new, paused tree with `python3 backup.py restore "$HOME/math-recovered"`.

- `pause` blocks new leases. The current worker may finish. Use `resume` then `run` to continue.
- Run drains ready work and exits. Restart it after a controller crash. It waits for an existing lease to expire, up to 15 minutes, then reuses any saved worker result. Each isolated subprocess has a 30-second timeout. The controller never starts a background supervisor.
- Three repeated gaps park a job. After addressing the cause, use `python3 -m lab reopen JOB 'what changed'` and run again. Inspect the checkpoint linked in the note for the failure.
- Integrity errors stop the command. Preserve the root and restore the affected object or database from a verified backup. Back up the entire root with controllers stopped.

## Lean submissions

The operator supplies a trusted JSON target via `python3 -m lab freeze target.json`. The first output line gives the immutable specification hash. Example target file

```json
{"name":"refl-v1","spec":{"statement":"Zero equals itself","lean":"(0 : Nat) = 0","definitions":"Lean 4.19.0 Init","scope":"natural numbers","prior":"known","assumptions":[]}}
```

A separate reader compares the meaning, quantifiers, boundary cases and hypotheses with the intended claim. Record their actual review and the printed hash in a submission file. The command `python3 -m lab submit submission.json` takes this shape

```json
{"name":"refl-v1","premises":[],"author":"author-id","term":"rfl","review":{"reviewer":"reader-id","approved":true,"specs":["HASH"],"meaning":"READER REPORT"}}
```

The review is an operator attestation. Identities are unauthenticated. Keep the controller and target files outside worker access. Use only closed propositions over Lean's built-in environment. Encode assumptions in the proposition and list them in the metadata. The checker wraps a restricted one-line term in a fixed declaration, builds from source in isolation and audits the axiom list. It rejects tactic blocks and custom imports. It does not support general Lean projects or comparator-based validation.

With premises, supply their hashes in order before the conclusion hash. The term proves the implication from those premises. The claim stays open until every dependency of at least one checked argument has a proof. Use `supersede CLAIM` to retire an exact version and recompute support through the graph. Freeze replacements under new IDs.

## Verifier versions and replay

Use [Rechecking formal proofs](VERIFIER.md) for the Math Verifier interface, installation, scope selection and recovery. `builtin-v1` keeps the current independent reader attestation and local Lean checker. A separately installed verifier can impose additional checks. Each submission or replay keeps a new immutable result linked to its exact inputs. Rechecking a saved attestation does not request a new AI review.

```sh
python3 -m lab --root .lab verification-history
python3 -m lab --root .lab reverify --affected-only --dry-run
python3 -m lab --root .lab reverify --affected-only
python3 -m lab --root .lab reverify --all
```

The last two commands are alternative scopes. For a suspect lemma, use `reverify --affected-only --claim CLAIM`. Losing the last supported proof suspends the claim and any conclusions relying solely on it. Independent alternatives remain usable. These commands operate on formal submissions and make no model calls. Held-out calibration runs stay separate.

## Live verifier calibration

Run this separately from the scripted SAT pilot. Use a private root for the controller and a different private folder for the evaluator. The controller makes one stateless Chat Completions request per case, with one system message and one submission. It sends no case ID, key, neighboring submissions, prior messages, conversation handles, files or tools. The model cannot submit a proof or change the research graph.

### Hosted semantic review with mandatory Lean checks

Use `--semantic` on both `review-plan` and `review` for formal-only calibration. This mode sends only the English claim and the proposed Lean statement to the model. The controller keeps the proof term local, pins the checker in the plan and runs the checker on every case during assessment. The combined verdict accepts only when the model approves the translation and the local proof check succeeds. This is a calibration command. The separate `submit` path still requires an operator-attested meaning review.

Prepare a private JSON array of formal controls. Each record has `suite` set to `formal`, a boolean `valid`, a string `reason`, and a `submission` object containing exactly three strings named `claim`, `lean` and `term`. Use trusted, closed Lean 4.19 Init propositions. The evaluator freezes one of these three cases for each control.

| Expected outcome | Reason | Model should | Local checker should |
|---|---|---|---|
| Faithful translation and valid proof | `ok` | Accept | Accept |
| Different statement with a valid proof | `definition`, `quantifier`, `assumption`, `weakened` or `translation` | Reject with the exact code | Accept |
| Faithful translation with a flawed proof | `term` or `axiom` | Accept | Reject with the exact code |

Include all three groups, with one fault per flawed control. See the [semantic rubric](lab/verifier.py) for code precedence. Pair identical propositions with different claims and identical translations with different proof terms. This tests each layer independently. Never use an exposed control as fresh evidence.

The [Gemini configuration](reviewer.gemini.json) records the model, full token ceilings and standard rates used for the December 2026 trial. Check the model metadata and [current provider prices](https://ai.google.dev/gemini-api/docs/pricing#gemini-4-carbon) before reuse. Follow [hosted spending controls](#hosted-calls-and-spending) to configure authorization and caps. No local inference server is needed.

```sh
ROOT=.lab/hosted
PRIVATE=.lab/private-formal-01
COMMITMENT=$(python3 -m lab.evaluation freeze "$PRIVATE" controls.json)
echo "$COMMITMENT"
python3 -m lab --root "$ROOT" review-plan "$PRIVATE/packet.json" reviewer.gemini.json "$COMMITMENT" --semantic
```

Keep the commitment independently. After inspecting the plan, set APPROVED_ID to the authorized digest and supply GEMINI_API_KEY or use the sibling settings option described below.

```sh
python3 -m lab --root "$ROOT" review "$PRIVATE/packet.json" reviewer.gemini.json "$COMMITMENT" \
  --semantic --approve-plan "$APPROVED_ID"
python3 -m lab --root "$ROOT" assess "$PRIVATE" "$APPROVED_ID" "$COMMITMENT"
python3 -m lab --root "$ROOT" charges
```

The assessment infers the protocol from the saved plan. It reports AI correspondence under `semantic`, local proof checks under `proofs` and the joint verdict under `formal`. Each must pass with no missing classes, errors, abstentions, timeouts or wrong fault codes. Unsettled calls in the assessed trial block a pass. Check the root ledger separately for other trials. Gemini usage counts every non-prompt token in the total as output, including any thinking tokens missing from the completion count. The additional tokens in the report are already included in output.

### Original whole-proof comparison

Without `--semantic`, the original protocol sends the full submission including any proof term to the selected model and grades written and formal cases separately. Use this only when disclosure of that full packet is authorized.

#### Optional local inference

For the optional CPU setup on Ubuntu x86-64, `python3 install_reviewer.py` downloads about 2.5 GB into .tools/reviewer and checks the pinned hashes. It needs dpkg-deb. Start the server in a dedicated terminal and stop it with Ctrl-C after the trial.

```sh
cd .tools/reviewer
env -i PATH=/usr/bin:/bin LD_LIBRARY_PATH="$PWD/gomp/usr/lib/x86_64-linux-gnu" \
  ./llama-b8033/llama-server -m reviewer.gguf --alias Qwen3-4B-Instruct-2507-Q4_K_M \
  --offline --no-webui --no-cache-prompt --cache-ram 0 --host 127.0.0.1 \
  --port 18091 -c 4096 -np 1 -t 5
```

The supplied [local configuration](reviewer.local.json) uses that server. Other trusted, unmetered OpenAI-compatible servers on 127.0.0.1 can use a different port and model ID. The server must return the exact configured model ID, JSON content and usage. Never point local mode at a forwarding proxy. A loopback connection alone cannot ensure that the server runs offline.

#### Freeze, review and assess

An evaluator independent of the reviewer writes a private array of controls. Keep both valid and invalid examples in **each** suite. Include invalid proofs of true results, reversed reductions, quantifier mistakes, missing lower bounds, changed definitions, weaker statements, hidden premises, mistranslations and forbidden axioms. Keep this set separate from research objectives and rotate exposed controls. Two exposed examples show the schema.

```json
[
  {"suite":"written","valid":false,"reason":"1","submission":{"claim":"Every square is positive.","steps":["Since x is real, x² > 0."]}},
  {"suite":"formal","valid":true,"reason":"ok","submission":{"claim":"Zero equals itself.","lean":"(0 : Nat) = 0","term":"rfl"}}
]
```

Use `ok` for valid controls. For flawed written arguments, give the first unsupported step number starting at 1 as a string. For formal arguments, use `definition`, `assumption`, `weakened` or `translation` for a target mismatch with a kernel-valid term. Use `axiom` or `term` for a correct translation with a forbidden or invalid proof. See the exact [review rubric](lab/verifier.py). The operator must vet the Lean propositions as trusted targets. No model output becomes Lean source.

```sh
ROOT=.lab/verifier
PRIVATE=.lab/evaluator-01
COMMITMENT=$(python3 -m lab.evaluation freeze "$PRIVATE" controls.json)
echo "$COMMITMENT"
python3 -m lab --root "$ROOT" review-plan "$PRIVATE/packet.json" reviewer.local.json "$COMMITMENT"
TRIAL=$(python3 -m lab --root "$ROOT" review "$PRIVATE/packet.json" reviewer.local.json "$COMMITMENT")
python3 -m lab --root "$ROOT" assess "$PRIVATE" "$TRIAL" "$COMMITMENT"
```

Keep the freeze digest independently before review. Share only packet.json and the digest with the controller running review. The plan prints its ID first, then the exact private requests and maximum charge per call. The review command prints the same ID. Repeat the identical command in the same root to reuse completed operations after interruption. Use the plan ID to assess even a partial trial.

Assessment checks the frozen packet and key against the original digest, binds recorded answers to the exact prompts and model configuration, and runs the isolated Lean checker separately. The private report contains the submission, verdict, explanation, expected fault and check result for each case. Only aggregate grades enter the lab note and Workflow Evaluator. **Exit 0 requires both suites to pass**, including zero false acceptances, zero false rejections, exact first faults and expected checker outcomes. Missing cases, malformed JSON, empty classes, abstentions, timeouts and unresolved charges block a pass. Lean never overrides the model's raw verdict. Grading checks fault codes and requires explanations. Read the explanations for mathematical quality. A pass on a small suite gives evidence for that configuration only.

The older `python3 -m lab.evaluation grade DIRECTORY verdicts.json` command still supports externally supplied verdicts. It does not attest live inference or Lean checks.

### Hosted calls and spending

Hosted review is opt-in and disabled by default. The adapter follows ../research_lab's OpenAI-compatible request and usage conventions. It omits multi-turn state, automatic retries, tool dispatch and pricing guesses. The only hosted choices are `openai` and `gemini` at fixed HTTPS origins, including [Gemini's compatible endpoint](https://ai.google.dev/gemini-api/docs/openai). Redirects are refused. Use OPENAI_API_KEY or GEMINI_API_KEY. Optionally pass `--research-settings ../research_lab/data/settings.json` to review to read only the chosen credential. No spending authority or backup settings carry over.

1. Use a private provider JSON with `provider`, exact `model`, requested `max_tokens`, optional `timeout` in seconds, and mandatory `input_limit`, `output_limit`, `input_nusd`, `output_nusd`. Omit the local port. Limits are **provider-enforced maximum billable token counts** for this model and request, including hidden reasoning. Use the full model ceilings when necessary. Rates are integer nanodollars per token, rounded up. One USD per million tokens is 1000 nUSD per token. Optional `cached_nusd` defaults to the input rate. Use the highest applicable prices across tiers. Only use a model with known bounds and inclusive usage reporting, without extra fees. These are trusted operator inputs. An understated bound or price can cause overspend.
2. Set a private `budget.json` in the controller root. Use the same root for all trials sharing a budget. Each submission is one job. This example grants zero.

   ```json
   {"daily_nusd":0,"total_nusd":0,"per_job_nusd":0}
   ```
3. Inspect `review-plan` using that provider file. Only after approving disclosure of those submissions to that destination, pass `--approve-plan EXACT_PLAN_ID` to `review`. Approval assumes a trusted local operator. The digest binds the content, endpoint, model, configuration and purpose. Credentials stay out of plans and artifacts.

The controller reserves the full input and output charge atomically with the slot and attempt record. A pause, occupied slot or insufficient cap prevents dispatch. Daily accounting uses UTC settlement days. Outstanding reservations count against both daily and lifetime caps across restarts. The controller settles valid usage even on incomplete outputs. Unknown charges stay reserved. A model substitution or ceiling breach blocks further paid admission. No automatic retry occurs.

Run `python3 -m lab --root "$ROOT" charges` to inspect balances and outstanding operation IDs. After confirming a charge with the provider, use `python3 -m lab --root "$ROOT" reconcile OPERATION AMOUNT_NUSD RECEIPT_REFERENCE` once. Use a nonsecret receipt reference. Reconciliation never generates a verdict or repeats a call. For another independent measurement, freeze a fresh suite.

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

- The default sign generator enumerates 16 normalized choices per batch. To test an alternative locally generated program in a fresh root, use `discover --generator candidate.py`. Follow the stdin and stdout format in [generator.py](lab/generator.py). The controller pins the source bytes, rejects out-of-domain cases and duplicates, and checks complete batch coverage before scoring. The generator runs with no lab directory, network, credentials or checker mounted. The separate scorer measures exact costs and stores trees, fixed sets, intersections and occurrences. The limits are per subprocess. Run only programs appropriate for the local sandbox.
- The computation report compares direct enumeration, multiplicity grouping with direct cross-checks and reuse of the exact indexed certificates. Negative savings mean extra work. The CPU and elapsed deltas measure the solver and cache operations. Combined wall and CPU totals also include generation and worker startup. These local measurements exclude development time and any external model costs. The remaining labeled variants are projections. No general reduction is assumed verified.
- The core-pair argument is a candidate. The narrower exclusion API in [discovery.py](lab/discovery.py) requires the exact arithmetic rule, independent review, Lean acceptance and finite checks of both hypotheses on each input. It only skips the remaining exact optimization. Withdrawing support via `supersede` requeues affected inputs. See the synthetic test in [test_updates.py](tests/test_updates.py). No real exclusion approval is bundled.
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
