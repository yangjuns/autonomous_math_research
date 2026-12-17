# Proof audit for adaptive width reduction

The claims in [the note](paper.md) agree with the definitions and theorems in [the proof](Main.lean) at the following SHA-256 digests.

```text
a96da1dadd61ee92b204896c37f49e80c248e79f28aaf83b821b1f50a7de252a  paper.md
f7dfbe1004ac03faf356d3c9160576326e5d69b9279e1dbae4f5ce569d95d8bb  Main.lean
```

## Statement review

All names are in `GuardCover`. `Input` gives a Boolean value to every natural-number variable. A literal pairs its variable with the satisfying bit. `Reduces` tests every permutation exposing three clause positions. Each such triple must contain a queried variable unless a queried literal satisfies the clause. Occurrences may repeat. `path` follows the input bit at each query, and `height` bounds the length of every path by `path_le`. Length counts repeated queries.

| Claim | Checked formal statement |
| --- | --- |
| Theorem 1 | `fixed_of_cover` quantifies over every formula, row list, tree and positive height budget. The tree must meet the budget and reduce the formula on every input. `Covers` requires a row falsifying the entire remainder for each triple, with the row allowed to depend on that triple. The conclusion supplies one list of length at most `1 + rows.length * (h - 1)` for all inputs. No width bound is used here. |
| Theorem 2, hypotheses | `Compatible` limits clause length to five. Uncolored literals must be false at their phase in clauses of length at least four. In each length-five clause, colored occurrences sharing a column must agree in `demand`. These are exactly the three conditions in the note. |
| Theorem 2, tests | `entry` gives the all-ones row followed by the four singleton rows. `test` uses the phase alone or its Boolean exclusive OR with the column entry. `pair`, `flip_false` and `test_pair` prove the required falsifications. `five_cover` covers every compatible formula with the list `fiveRows`. Rows may coincide as total inputs. |
| Theorem 2, conclusion | `signed_four` applies the conversion with five rows. Its positive height hypothesis makes natural-number subtraction agree with the bound in the note. The existential query list precedes the universal input quantifier, giving a single list of length at most `5 * h - 4`. |

The proof assumes a compatible assignment of colors and phases for the specialized result. It establishes neither their existence for every formula nor optimality of the bound. It does not decide SAT or P versus NP. This audit does not establish priority or peer review.

## Clean build

The independent check copied only `Main.lean` into an empty directory and ran Lean 4.19.0 (commit `6caaee842e94`) with `LEAN_PATH=.` and warnings treated as errors. The build succeeded. `lean --deps Main.lean` reported only the toolchain's implicit `Init`. A fresh import of the resulting module confirmed the theorem types and axiom reports. The proof of `flip_false` uses ordinary kernel-checked `decide`. The source contains no admitted proof, extra axiom, native decision procedure or external enumeration.

| Theorem | Dependencies reported by `#print axioms` |
| --- | --- |
| `fixed_of_cover` | `propext`, `Quot.sound` |
| `five_cover`, `signed_four` | `propext`, `Classical.choice`, `Quot.sound` |
