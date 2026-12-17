# Proof audit for binary inner-product orthogonality

The claims in [the note](paper.md) agree with the definitions and theorems in [the proof](Main.lean) at the following SHA-256 digests.

```text
f3023fd3068beeecb81773dbf2fb4c4aa7195b55cba956f7ff253a19ad54fea5  paper.md
1260e25c78a88192bfa0d5c3a577de048ab7f3b330c5d7a8006d5a72fb8a1c45  Main.lean
```

## Statement review

All names are in `Projection`. Each of the two inputs has type `Fin n → Bool`. The function `dot` takes the XOR of their coordinatewise products and returns false on the empty pair. A literal specifies one side, one coordinate of that side and the bit falsifying the literal. The types leave no room for auxiliary variables. Lists permit clauses of arbitrary length, including empty clauses, and charge repeated clauses separately.

| Claim | Checked formal statement |
| --- | --- |
| Exact representation | For every input pair, `Exact` equates zero inner product with the conjunction of the side predicate and absence of any rejecting clause. `Reject` requires every literal of a clause to be false. Both directions of the equivalence are required. |
| Side condition | `Affine` requires closure under coordinatewise XOR of three accepted pairs. `axes` proves the zero inner product on either axis. In `sharp_lower`, exactness on the two axes and the origin forces the side predicate to hold on every pair. |
| Counting the rejection sets | `box_reject` proves the mixing property of every clause. `IsCover` requires an exact union for the chosen parity. In `lower`, `incompatible` and `three_parts` prevent double counting across slices 01, 10 and 11. The induction covers both parities, including dimension zero. The construction may overlap on slice 00. |
| Lower bound | `sharp_lower` quantifies over every natural number of coordinates and every clause list and side predicate satisfying the two hypotheses. It proves universality of the side predicate and the inequality `3^n - 1 ≤ 2 * L.length`. |
| Matching upper bound | `build` constructs the two rejection covers. `size` proves their lengths and `complete` verifies exact coverage via `lift_rule`. For every natural number of coordinates, `sharp_upper` gives a clause list with constant true side predicate and `2 * L.length = 3^n - 1`. This includes the empty list at dimension zero. |

The result measures exact representation on the original bits. It gives no lower bound on solving time or on representations that introduce auxiliary variables. It does not resolve P versus NP. This audit does not establish priority or peer review.

## Clean build

The independent check copied only `Main.lean` into an empty directory and ran Lean 4.19.0 (commit `6caaee842e94`) with `LEAN_PATH=.` and warnings treated as errors. The build succeeded. `lean --deps Main.lean` reported only the toolchain's `Init` and `Std`. A fresh import of the resulting module confirmed the types and axiom reports of all twelve theorems. Finite Boolean cases use ordinary kernel-checked `decide`. The source contains no admitted proof, extra axiom, native decision procedure or external enumeration.

| Theorem | Dependencies reported by `#print axioms` |
| --- | --- |
| `sharp_lower` | `propext`, `Classical.choice`, `Quot.sound` |
| `sharp_upper` | `propext`, `Quot.sound` |
