# Proof verification and calibration

Run commands from the repository root. [Submit a Lean proof](#lean-submissions), [recheck saved proofs](#choose-the-scope) or [calibrate a live verifier](#live-verifier-calibration). Only calibration uses model calls in this guide.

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

## Rechecking formal proofs

Math Research keeps the claims, proof terms, reviews, dependency graph and verification history. A verifier evaluates one argument at a time. Rechecking uses stored inputs and runs neither research jobs nor model inference. It makes no API calls.

`builtin-v1` keeps the current independent reader attestation and local Lean checker. A separately installed verifier can impose additional checks. Each submission or replay keeps a new immutable result linked to its exact inputs. Rechecking a saved attestation does not request a new AI review.

## Choose the scope

Use the root that received the original `submit` commands. The examples assume `ROOT=.lab`. Replace `lemma-A` with a frozen claim ID.

| Situation | Command after `python3 -m lab --root "$ROOT"` |
|---|---|
| Inspect all checks for a claim | `verification-history lemma-A` |
| Inspect checks across the lab | `verification-history` |
| Preview work after an update | `reverify --affected-only --dry-run` |
| Replay changed, legacy or disabled proofs | `reverify --affected-only` |
| Investigate a lemma and dependent arguments | `reverify --affected-only --claim lemma-A` |
| Start with one proof and follow its dependent arguments | `reverify --affected-only --proof ARTIFACT` |
| Replace a specific version and recheck dependent arguments | `reverify --affected-only --from-verifier v1.2 --verifier v2.0` |
| Rebuild every eligible proof with a replacement | `reverify --all --verifier v2.0` |
| Rebuild every eligible proof with current settings | `reverify --all` |

Use a full replay for a checker bug with unknown reach. For a known issue, choose one of the three selectors with `--affected-only`. A selector forces replay even if the fingerprint is unchanged. It follows premise edges transitively, leaving unrelated alternatives alone. `--from-verifier` matches the last check of each argument. Without a selector, the lab compares each latest fingerprint against its target and retries disabled arguments. In both cases it recomputes support across the graph.

A replay covers previously accepted formal arguments, including conditional compositions and proofs disabled by a later check. It excludes arguments with retired statements or retired direct premises. A rejected initial submission has no proof edge. Correct it and submit again. SAT witnesses, drafts and calibration packets have separate verification procedures.

## Read the result

`submit` prints the receipt ID first. In `verification-history`, `artifact` identifies the stable proof, `inputs` identifies the submitted JSON, and `receipt` identifies the result of one check. Read any object at `$ROOT/objects/ID`. Each new receipt records its time, attempt, previous receipt, exact submitted inputs, checker and environment fingerprint, verifier version, decision and reason. A prepared request links the ordered frozen specifications, the implication target and the proof term. Successful Lean checks include the source, kernel output and actual Lean version. Old recorded successes appear as `legacy`. For older proofs without attempt logs the lab can recover only the recognized one-line Lean wrapper. Keep the original objects and database together.

A proof can pass while its conclusion still depends on an open lemma. Only a complete chain of accepted arguments establishes `formally proved`. A failed or inconclusive recheck disables its argument. A previously proved claim with no remaining support becomes `open` with validation `suspended`. This also happens downstream. A separate complete proof keeps a claim available. Lost discovery exclusions reopen for direct checking. Successful repairs can restore support automatically.

Each proof commits separately. A newer result or a retired input prevents an older in-flight check from taking effect. The command exits with status 1 if any selected check failed, was inconclusive or became stale. Check the separate `suspended` list even after exit 0. A paused lab blocks replay. After an interruption rerun the original command to force the same scope, or use `--affected-only` with the intended replacement to finish migration. Untested proofs retain their previous status until checked. During an investigation of a known fault, keep research workers stopped until the affected scope has been covered.

## Install a Math Verifier release

The built-in version `builtin-v1` checks that an independent reader approved the exact specification hashes and rebuilds the proof with Lean. It reuses the recorded meaning review. If the original review itself is suspect, obtain a fresh independent assessment. Replaying the same attestation cannot establish that the original interpretation was correct. A new review can be supplied in a new submission. Keep any disputed older argument out of use by rechecking it with a verifier that evaluates the disputed issue.

To install another verifier, place its trusted, self-contained Python adapter at `$ROOT/verifiers/v2.0.py`. Use a new version name for each release. A version is a label, never a path. The controller hashes the adapter and runs the pinned bytes in Bubblewrap with Python isolated mode, a clean environment, a 30-second timeout and an output limit below 64 KiB. It mounts no lab directory, network, secrets or sibling checkout. Adapter source is archived with the proof, so keep credentials out of the file.

```sh
python3 -m lab --root "$ROOT" reverify --all --verifier v2.0 --dry-run
python3 -m lab --root "$ROOT" reverify --all --verifier v2.0
python3 -m lab --root "$ROOT" verification-history
```

After reviewing the migration, set the default for this root with `printf '%s\n' v2.0 > "$ROOT/verifiers/default"`. An explicit `--verifier` on `submit` or `reverify` takes precedence. Without either setting an existing proof retains its last installed version, and new or legacy proofs use `builtin-v1`. An unknown version stops the command. Changing the default does not initiate replay.

## Adapter protocol

The adapter reads exactly one UTF-8 JSON request from standard input. The protocol identifier is `math-verifier/1`. Hash the original input bytes using SHA-256 before parsing. The request contains these fields.

| Field | Meaning |
|---|---|
| `protocol`, `version` | Interface identifier and requested adapter version |
| `conclusion` | Object with claim `id`, specification `hash` and full frozen `spec` |
| `premises` | Ordered array of objects in the same format |
| `target` | Exact Lean implication built from these propositions |
| `term` | Original restricted Lean proof term |

The adapter receives no previous verdict or reader report. Write exactly one JSON object to standard output. An example response for an unsupported input is

```json
{"protocol":"math-verifier/1","version":"v2.0","request_hash":"REPLACE_WITH_SHA256_OF_STDIN","decision":"abstain","reason":"This release cannot interpret the supplied definitions."}
```

Use `accept`, `reject` or `abstain` and a nonempty reason. Include optional model and prompt identifiers in the response if applicable. The receipt preserves the response. A mismatched hash, protocol or version, malformed output, timeout or crash cannot approve a proof. Every acceptance still requires the independent attestation and local Lean check. The [integration tests](../tests/test_reverification.py) exercise the protocol with synthetic adapters.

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

Include all three groups, with one fault per flawed control. See the [semantic rubric](../lab/verifier.py) for code precedence. Pair identical propositions with different claims and identical translations with different proof terms. This tests each layer independently. Never use an exposed control as fresh evidence.

The [Gemini configuration](../reviewer.gemini.json) records the model, full token ceilings and standard rates used for the December 2026 trial. Check the model metadata and [current provider prices](https://ai.google.dev/gemini-api/docs/pricing#gemini-4-carbon) before reuse. Follow [hosted spending controls](#hosted-calls-and-spending) to configure authorization and caps. No local inference server is needed.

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

The supplied [local configuration](../reviewer.local.json) uses that server. Other trusted, unmetered OpenAI-compatible servers on 127.0.0.1 can use a different port and model ID. The server must return the exact configured model ID, JSON content and usage. Never point local mode at a forwarding proxy. A loopback connection alone cannot ensure that the server runs offline.

#### Freeze, review and assess

An evaluator independent of the reviewer writes a private array of controls. Keep both valid and invalid examples in **each** suite. Include invalid proofs of true results, reversed reductions, quantifier mistakes, missing lower bounds, changed definitions, weaker statements, hidden premises, mistranslations and forbidden axioms. Keep this set separate from research objectives and rotate exposed controls. Two exposed examples show the schema.

```json
[
  {"suite":"written","valid":false,"reason":"1","submission":{"claim":"Every square is positive.","steps":["Since x is real, x² > 0."]}},
  {"suite":"formal","valid":true,"reason":"ok","submission":{"claim":"Zero equals itself.","lean":"(0 : Nat) = 0","term":"rfl"}}
]
```

Use `ok` for valid controls. For flawed written arguments, give the first unsupported step number starting at 1 as a string. For formal arguments, use `definition`, `assumption`, `weakened` or `translation` for a target mismatch with a kernel-valid term. Use `axiom` or `term` for a correct translation with a forbidden or invalid proof. See the exact [review rubric](../lab/verifier.py). The operator must vet the Lean propositions as trusted targets. No model output becomes Lean source.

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
