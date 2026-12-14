# Rechecking formal proofs

Math Research keeps the claims, proof terms, reviews, dependency graph and verification history. A verifier evaluates one argument at a time. Rechecking uses stored inputs and runs neither research jobs nor model inference. It makes no API calls.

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

Use `accept`, `reject` or `abstain` and a nonempty reason. Include optional model and prompt identifiers in the response if applicable. The receipt preserves the response. A mismatched hash, protocol or version, malformed output, timeout or crash cannot approve a proof. Every acceptance still requires the independent attestation and local Lean check. The [integration tests](tests/test_reverification.py) exercise the protocol with synthetic adapters.
