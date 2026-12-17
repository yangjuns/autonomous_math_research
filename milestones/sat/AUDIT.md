# Proof audit for exact residual counts

The claims in [the note](paper.md) agree with the definitions and theorems in [the proof](Main.lean) at the following SHA-256 digests.

```text
cfe160bdeac60ca2fd9827690b69d4d65ecd26523a27e888b0a0059a2d17da73  paper.md
12d927b672738523b10f5a484e9c48c8a2f91006022120053bebc8ede6053305  Main.lean
```

## Statement review

All names are in `Residuals`. The arguments to `clauses` are the three bits of a single positive clause and its all-negative counterpart. Each stage in `block` names the read positions first. The products in `bits` and `formula` supply independent variables in separate blocks. Empty tuples use `Unit`, and the empty conjunction returns true.

| Claim | Checked formal statement |
| --- | --- |
| Exact function counts | `LiveCount` and `AllCount` require a list without duplicates of the stated length and an equivalence for membership for every Boolean function on the remaining domain. `Live` requires a satisfying assignment. |
| Single-block table | `fresh_count`, `one_count`, `two_count` and `full_count` give 1, 2, 3 and 1 live functions. `block_zero` characterizes the only stage that can force false. |
| Product rule | `product_count` multiplies the live counts given for the two independent factors. `join_injective` uses liveness of both factors to recover them by projection. `product_zero` takes an inhabitant of each read domain, supplied by `assignment` in the induction. |
| Whole formula | For every stage list, `exact_live` gives the product of the powers of two and three, `exact_zero` gives the equivalence with membership of the full stage, and `exact_total` adds exactly one function in that case via `count_with_zero`. The list may be empty. |

The count uses extensional function equality at a specified cut. The proof does not treat shared variables, adaptive solver costs, or P versus NP. This audit assesses mathematical scope and compilation. It does not establish priority or peer review.

## Clean build

The independent check copied only `Main.lean` into an empty directory and ran Lean 4.19.0 (commit `6caaee842e94`) with `LEAN_PATH=.` and warnings treated as errors. The build succeeded. `lean --deps Main.lean` reported only the toolchain's `Init` and `Std`. A fresh import of the resulting module confirmed the theorem types and axiom reports. The source contains no admitted proof, extra axiom, native decision procedure or external enumeration.

| Theorem | Dependencies reported by `#print axioms` |
| --- | --- |
| `product_count`, `exact_live` | `propext`, `Quot.sound` |
| `product_zero`, `exact_zero`, `exact_total` | `propext`, `Classical.choice`, `Quot.sound` |
